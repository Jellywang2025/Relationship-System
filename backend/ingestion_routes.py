import json
import re
import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field, StringConstraints, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from backend.db import read_db, write_db
from backend.ingestion import QueueWorker, snapshot
from backend.ingestion_review import Commit, approve, matches, preview, review_signature
from backend.ingestion_sources import MAX_TEXT, Source, source_target, wiki_link_title
from backend.outbound import OutboundURLRejected
from backend.record_store import one
from backend.records import official_row
from backend.records_models import Input, Name, new_id, normalize_short_name, now, parse

router = APIRouter(prefix="/api/ingestion")
RawText = Annotated[str, StringConstraints(min_length=1, max_length=MAX_TEXT)]
URL = Annotated[str, StringConstraints(max_length=2048)]
SUMMARY_FIELDS = (
    "id",
    "batch_id",
    "input_name",
    "display_name",
    "input_hint",
    "input_url",
    "target_official_id",
    "source_doc_id",
    "status",
    "error_message",
    "paste_url",
    "official_id",
    "revision",
    "created_at",
    "updated_at",
)


class Pasted(Input):
    input_raw_text: RawText
    source_url: URL | None = None
    source_note: Name | None = None


class UploadOptions(Input):
    source_url: URL | None = None
    source_note: Name | None = None
    official_id: Name | None = None


class TaskInput(Input):
    input_name: Name | None = None
    input_hint: Name | None = None
    input_raw_text: RawText | None = None
    source_url: URL | None = None
    source_note: Name | None = None
    official_id: Name | None = None
    url: URL | None = None

    @model_validator(mode="after")
    def one_input(self):
        if (
            sum(value is not None for value in (self.input_name, self.input_raw_text, self.url))
            != 1
        ):
            raise ValueError("请选择一种采集方式")
        if (self.source_url or self.source_note) and self.input_raw_text is None:
            raise ValueError("来源备注仅用于粘贴原文")
        if self.input_hint and not self.input_name:
            raise ValueError("辨认线索仅用于按姓名采集")
        return self


class Batch(Input):
    names: Annotated[str, StringConstraints(min_length=1, max_length=52_000)]


class Revision(Input):
    revision: Annotated[int, Field(ge=0)]


class Selected(Revision):
    url: URL


class AddPaste(Pasted, Revision):
    pass


def task_row(conn: sqlite3.Connection, identifier: str) -> dict:
    return one(conn, "SELECT * FROM ingestion_tasks WHERE id=?", (identifier,), "采集任务不存在")


def task_summary(row: sqlite3.Row | dict) -> dict:
    return {field: row[field] for field in SUMMARY_FIELDS}


def source_row(conn: sqlite3.Connection, identifier: str | None) -> dict | None:
    if identifier is None:
        return None
    return dict(
        one(conn, "SELECT * FROM source_documents WHERE id=?", (identifier,), "原文快照不存在")
    )


def allowed_source(url: str) -> str:
    try:
        return source_target(url)
    except OutboundURLRejected as exc:
        raise HTTPException(422, str(exc)) from None


def local_source_url(url: str | None) -> str | None:
    # 原出处允许保留政府链接供研究者核对，始终作为文本元数据保存。
    from urllib.parse import urlsplit

    if not url:
        return None
    if len(url) > 2048 or any(c.isspace() or ord(c) < 32 or c in "\\\x7f" for c in url):
        raise HTTPException(422, "原出处链接格式不正确")
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (
            parsed.scheme in {"https", "http"}
            and parsed.hostname
            and parsed.username is None
            and port != 0
            and "%" not in parsed.netloc
        ):
            return url
    except ValueError:
        pass
    raise HTTPException(422, "原出处链接格式不正确")


def manual_snapshot(
    conn: sqlite3.Connection, raw: str, url: str | None, note: str | None, source_type: str
) -> str:
    if not raw.strip() or len(raw) > MAX_TEXT or "\x00" in raw:
        raise HTTPException(422, "请提供非空纯文本原文，最多十万字")
    return snapshot(conn, Source(source_type, "", raw), url=local_source_url(url), note=note)


def insert_task(
    conn: sqlite3.Connection,
    *,
    name: str | None = None,
    hint: str | None = None,
    url: str | None = None,
    target: str | None = None,
    source_id: str | None = None,
    batch_id: str | None = None,
) -> dict:
    identifier = new_id()
    created = now()
    if target:
        official_row(conn, target)
    conn.execute(
        """
        INSERT INTO ingestion_tasks
            (id,batch_id,input_name,input_hint,input_url,target_official_id,source_doc_id,
             status,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,'queued',?,?)
        """,
        (identifier, batch_id, name, hint, url, target, source_id, created, created),
    )
    return task_summary(task_row(conn, identifier))


def wake(request: Request) -> None:
    worker: QueueWorker = request.app.state.ingestion_worker
    worker.wake.set()


def batch_rows(data: Batch) -> list[tuple[str, str | None]]:
    rows = [line for line in data.names.splitlines() if line.strip(" \t\ufeff")]
    if not 1 <= len(rows) <= 100:
        raise HTTPException(422, "每批须提交 1 至 100 行名单")
    unique = {}
    for index, line in enumerate(rows, start=1):
        values = re.split("[,，]", line, maxsplit=1)
        name = normalize_short_name(values[0])
        hint = normalize_short_name(values[1]) if len(values) > 1 else ""
        if not wiki_link_title(name) or len(hint) > 256:
            raise HTTPException(422, f"名单第 {index} 行的姓名或线索格式不正确")
        unique[name, hint or None] = None
    return list(unique)


@router.post("/batches/preview")
def batch_preview(data: Batch):
    return {"items": [{"input_name": name, "input_hint": hint} for name, hint in batch_rows(data)]}


@router.post("/batches", status_code=201)
def submit_batch(request: Request, data: Batch):
    rows, batch_id = batch_rows(data), new_id()
    with write_db(request) as conn:
        items = [insert_task(conn, name=name, hint=hint, batch_id=batch_id) for name, hint in rows]
    wake(request)
    return {"id": batch_id, "items": items}


@router.get("/tasks")
def list_tasks(
    request: Request,
    batch_id: Name | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with read_db(request) as conn:
        items = conn.execute(
            f"""
            SELECT {",".join(SUMMARY_FIELDS)}
            FROM ingestion_tasks WHERE (? IS NULL OR batch_id=?)
            ORDER BY CASE WHEN status IN ('committed','skipped') THEN 1 ELSE 0 END,
                created_at DESC, rowid DESC LIMIT ? OFFSET ?
            """,
            (batch_id, batch_id, limit, offset),
        ).fetchall()
        counts = dict(
            conn.execute(
                """
            SELECT status,count(*) FROM ingestion_tasks WHERE (? IS NULL OR batch_id=?)
            GROUP BY status
            """,
                (batch_id, batch_id),
            )
        )
        return {"items": [task_summary(row) for row in items], "counts": counts}


@router.post("/tasks", status_code=201)
def enqueue(request: Request, data: TaskInput):
    url = allowed_source(data.url) if data.url is not None else None
    name = normalize_short_name(data.input_name) if data.input_name else None
    if name is not None and not wiki_link_title(name):
        raise HTTPException(422, "请输入有效姓名")
    with write_db(request) as conn:
        source_id = None
        if data.input_raw_text is not None:
            source_id = manual_snapshot(
                conn, data.input_raw_text, data.source_url, data.source_note, "manual_paste"
            )
        result = insert_task(
            conn,
            name=name,
            hint=data.input_hint,
            url=url,
            target=data.official_id,
            source_id=source_id,
        )
    wake(request)
    return result


@router.post("/tasks/upload", status_code=201)
async def upload(request: Request):
    length = request.headers.get("content-length", "")
    if not length.isascii() or not length.isdecimal() or len(length) > 10:
        raise HTTPException(411, "上传文件需要提供请求长度")
    if int(length) > MAX_TEXT * 4 + 16_384:
        raise HTTPException(413, "文件过大，请仅提交需要核对的履历原文")
    async with request.form(max_files=1, max_fields=3, max_part_size=8192) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not (file.filename or "").lower().endswith(
            (".txt", ".md")
        ):
            raise HTTPException(422, "请选择 TXT 或 Markdown 文件")
        options = parse(
            UploadOptions, {key: form[key] for key in UploadOptions.model_fields if key in form}
        )
        data = await file.read(MAX_TEXT * 4 + 4)
    if len(data) > MAX_TEXT * 4 + 3:
        raise HTTPException(413, "文件过大，请仅提交需要核对的履历原文")
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeError:
        raise HTTPException(422, "请使用 UTF-8 编码的纯文本文件") from None

    def save_upload():
        with write_db(request) as conn:
            source_id = manual_snapshot(
                conn, raw, options.source_url, options.source_note, "file_upload"
            )
            return insert_task(conn, target=options.official_id, source_id=source_id)

    result = await run_in_threadpool(save_upload)
    wake(request)
    return result


@router.get("/tasks/{identifier}")
def get_task(
    request: Request,
    identifier: str,
    official_id: Name | None = None,
    candidate_name: Name | None = None,
):
    with read_db(request) as conn:
        task = task_row(conn, identifier)
        source = source_row(conn, task["source_doc_id"])
        return {
            **task_summary(task),
            "source": source,
            "disambiguation_candidates": json.loads(task["candidates_json"]),
            "draft": preview(conn, task, source, official_id) if source else None,
            "review_matches": matches(conn, candidate_name, task, source or {})
            if candidate_name
            else [],
        }


def expect(task: dict, revision: int, *states: str) -> None:
    if task["revision"] != revision or task["status"] not in states:
        raise HTTPException(409, "采集任务状态已变化，请刷新后再操作")


def requeue(
    conn: sqlite3.Connection,
    identifier: str,
    *,
    url: str | None,
    source_id: str | None,
) -> dict:
    conn.execute(
        """
        UPDATE ingestion_tasks SET status='queued', input_url=?, source_doc_id=?, draft_json=NULL,
            display_name=NULL, candidates_json='[]', paste_url=NULL, error_message=NULL,
            revision=revision+1, updated_at=? WHERE id=?
        """,
        (url, source_id, now(), identifier),
    )
    return task_summary(task_row(conn, identifier))


@router.post("/tasks/{identifier}/select")
def select_candidate(request: Request, identifier: str, data: Selected):
    with write_db(request) as conn:
        task = task_row(conn, identifier)
        expect(task, data.revision, "disambiguation_required")
        if data.url not in {candidate["url"] for candidate in json.loads(task["candidates_json"])}:
            raise HTTPException(422, "请从本次返回的候选条目中选择")
        result = requeue(conn, identifier, url=allowed_source(data.url), source_id=None)
    wake(request)
    return result


@router.post("/tasks/{identifier}/paste")
def paste_task(request: Request, identifier: str, data: AddPaste):
    with write_db(request) as conn:
        task = task_row(conn, identifier)
        expect(task, data.revision, "failed", "manual_paste_required", "disambiguation_required")
        source_id = manual_snapshot(
            conn,
            data.input_raw_text,
            data.source_url or task["paste_url"],
            data.source_note,
            "manual_paste",
        )
        result = requeue(conn, identifier, url=None, source_id=source_id)
    wake(request)
    return result


@router.post("/tasks/{identifier}/retry")
def retry_task(request: Request, identifier: str, data: Revision):
    with write_db(request) as conn:
        task = task_row(conn, identifier)
        expect(task, data.revision, "failed", "pending_review")
        result = requeue(conn, identifier, url=task["input_url"], source_id=task["source_doc_id"])
    wake(request)
    return result


@router.post("/tasks/{identifier}/skip")
def skip_task(request: Request, identifier: str, data: Revision):
    with write_db(request) as conn:
        task = task_row(conn, identifier)
        expect(
            task,
            data.revision,
            "queued",
            "failed",
            "pending_review",
            "manual_paste_required",
            "disambiguation_required",
        )
        conn.execute(
            """
            UPDATE ingestion_tasks SET status='skipped', revision=revision+1, updated_at=?
            WHERE id=?
            """,
            (now(), identifier),
        )
        return task_summary(task_row(conn, identifier))


@router.post("/tasks/{identifier}/commit")
def commit_task(request: Request, identifier: str, data: Commit):
    with write_db(request) as conn:
        task = task_row(conn, identifier)
        if (
            task["status"] == "committed"
            and data.revision == task["revision"] - 1
            and task["commit_signature"] == review_signature(data)
        ):
            return task_summary(task)
        expect(task, data.revision, "pending_review", "failed")
        source = source_row(conn, task["source_doc_id"])
        if source is None:
            raise HTTPException(409, "请先提供可核对的原文")
        approve(conn, task, source, data)
        return task_summary(task_row(conn, identifier))
