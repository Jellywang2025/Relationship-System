from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from backend import (
    auth,
    backup,
    ingestion,
    ingestion_routes,
    record_orgs,
    record_queries,
    record_routes,
    relations_routes,
    settings,
)
from backend.bootstrap import initialize_store
from backend.config import Config
from backend.db import Database

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


def create_app(*, run_ingestion: bool = False) -> FastAPI:
    config = Config.from_env()
    database = Database(config)
    worker = ingestion.new_worker()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize_store(database, config)
        ingestion.recover_tasks(database)
        thread = ingestion.start_worker(app) if run_ingestion else None
        try:
            yield
        finally:
            if thread is not None:
                await run_in_threadpool(ingestion.stop_worker, worker, thread)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.database = database
    app.state.ingestion_worker = worker

    @app.middleware("http")
    async def protect_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path.startswith("/api/"):
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                origins = request.headers.getlist("origin")
                expected = config.public_origin or f"{request.url.scheme}://{request.url.netloc}"
                if (origins and origins != [expected]) or (
                    not origins and request.headers.get("sec-fetch-site") == "cross-site"
                ):
                    return JSONResponse(
                        {"detail": "请求来源不受信任"},
                        status_code=403,
                        headers={"Cache-Control": "no-store"},
                    )
            if (request.method, request.url.path) not in {
                ("GET", "/api/health"),
                ("POST", "/api/auth/login"),
            }:
                try:
                    await run_in_threadpool(auth.require_session, request)
                except HTTPException as exc:
                    return JSONResponse(
                        {"detail": exc.detail},
                        status_code=exc.status_code,
                        headers={"Cache-Control": "no-store"},
                    )
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
        else:
            response = await call_next(request)
            response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError):
        return JSONResponse({"detail": "输入内容格式不正确"}, status_code=422)

    @app.get("/api/health")
    def health():
        with database.read() as conn:
            conn.execute("SELECT 1 FROM schema_migrations LIMIT 1").fetchone()
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(settings.router)
    app.include_router(backup.router)
    app.include_router(record_orgs.router)
    app.include_router(record_routes.router)
    app.include_router(record_queries.router)
    app.include_router(ingestion_routes.router)
    app.include_router(relations_routes.router)

    frontend = config.frontend_dir
    if (frontend / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def serve_app(path: str):
            if path == "api" or path.startswith("api/"):
                return JSONResponse({"detail": "接口不存在"}, status_code=404)
            return FileResponse(frontend / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def create_server_app() -> FastAPI:
    return create_app(run_ingestion=True)
