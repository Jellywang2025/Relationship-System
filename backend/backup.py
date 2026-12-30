import shutil
import sqlite3
import tempfile
from collections.abc import AsyncGenerator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from backend.auth import PASSWORD_HASHER, require_session, session_in_connection
from backend.db import (
    Database,
    DatabaseError,
    database_version,
    get_db,
    migrate,
    migration_files,
    read_db,
)
from backend.relations import recompute
from backend.settings import read_runtime_settings

MAX_BACKUP_BYTES = 256 * 1024 * 1024
UPLOAD_LIMIT = MAX_BACKUP_BYTES + 16 * 1024
router = APIRouter(prefix="/api/backup")


class UploadTooLarge(MultiPartException):
    pass


def _schema(conn: sqlite3.Connection) -> list[tuple]:
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
        )
    ]


def _check_database(conn: sqlite3.Connection, version: int) -> None:
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as expected:
        expected.execute("PRAGMA trusted_schema = OFF")
        migrate(expected, initialize=True, target=version)
        if _schema(conn) != _schema(expected):
            raise DatabaseError("备份数据库结构不匹配")
    check = conn.execute("PRAGMA integrity_check").fetchall()
    if [tuple(row) for row in check] != [("ok",)]:
        raise DatabaseError("备份未通过完整性检查")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise DatabaseError("备份未通过外键检查")
    owner = conn.execute("SELECT password_hash FROM admin WHERE id = 1").fetchone()
    try:
        if owner is None or PASSWORD_HASHER.check_needs_rehash(owner["password_hash"]):
            raise DatabaseError("备份管理员凭据不兼容")
        # 参数检查限制资源消耗，实际验证再检查编码能否被 Argon2 读取。
        PASSWORD_HASHER.verify(owner["password_hash"], "relationship-backup-format-check")
    except VerifyMismatchError:
        pass
    except (InvalidHashError, VerificationError):
        raise DatabaseError("备份管理员凭据不兼容") from None


def _prepare(db: Database, upload: BinaryIO, path: Path, *, restore: bool = False) -> int:
    upload.seek(0, 2)
    size = upload.tell()
    if size > MAX_BACKUP_BYTES:
        raise HTTPException(413, "备份文件超过 256 MiB")
    upload.seek(0)
    if upload.read(16) != b"SQLite format 3\x00":
        raise DatabaseError("请选择脉络导出的 SQLite 备份")
    upload.seek(0)
    with path.open("wb") as output:
        shutil.copyfileobj(upload, output, length=1024 * 1024)
    migrations = migration_files()
    with closing(db.connect(path, readonly=True)) as conn:
        version = database_version(conn, migrations)
        if version < 2:
            raise DatabaseError("备份版本缺少设置或管理员信息")
        _check_database(conn, version)
        read_runtime_settings(conn)

    with closing(db.connect(path)) as conn:
        migrate(conn)
        if version < len(migrations):
            _check_database(conn, len(migrations))
            read_runtime_settings(conn)
        # 会话属于当前运行中的实例，不能从历史副本复活。
        conn.execute("DELETE FROM sessions")
        if restore:
            conn.execute("BEGIN IMMEDIATE")
            recompute(conn, set(), force=True)
            conn.commit()
    return len(migrations)


def _handle_upload(request: Request, upload: BinaryIO, restore: bool):
    db = get_db(request)
    with tempfile.TemporaryDirectory(prefix="relationship-restore-") as directory:
        path = Path(directory).resolve() / "snapshot.sqlite"
        try:
            version = _prepare(db, upload, path, restore=restore)
        except DatabaseError as exc:
            raise HTTPException(400, str(exc)) from None
        except (RuntimeError, UnicodeError):
            raise HTTPException(400, "备份的加密设置无法读取，请核对主密钥") from None
        except sqlite3.DatabaseError:
            raise HTTPException(400, "备份损坏或数据库结构不兼容") from None

        if restore:
            try:
                # SQLite 把目标更新放在同一事务中，中途出错时保留原库。
                with db.exclusive() as live, closing(db.connect(path, readonly=True)) as source:
                    session_in_connection(live, request)
                    source.backup(live)
            except sqlite3.DatabaseError:
                raise HTTPException(503, "恢复未完成，原数据库已保留") from None
        return {"valid": True, "schema_version": version}


async def _limited_stream(request: Request) -> AsyncGenerator[bytes, None]:
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > UPLOAD_LIMIT:
            raise UploadTooLarge("备份文件超过 256 MiB")
        yield chunk


async def _upload(request: Request, *, restore: bool):
    await run_in_threadpool(require_session, request)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise HTTPException(400, "请选择 SQLite 备份文件")
    parser = MultiPartParser(
        request.headers, _limited_stream(request), max_files=1, max_fields=1, max_part_size=1024
    )
    try:
        form = await parser.parse()
    except UploadTooLarge:
        raise HTTPException(413, "备份文件超过 256 MiB") from None
    except MultiPartException:
        raise HTTPException(400, "上传格式不正确") from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise HTTPException(400, "请选择 SQLite 备份文件")
        if restore and form.get("confirm") != "true":
            raise HTTPException(400, "请确认覆盖当前数据库")
        return await run_in_threadpool(_handle_upload, request, upload.file, restore)
    finally:
        await form.close()


@router.get("")
def export(request: Request):
    directory = tempfile.TemporaryDirectory(prefix="relationship-backup-")
    path = Path(directory.name).resolve() / "snapshot.sqlite"
    try:
        db = get_db(request)
        with read_db(request) as live, closing(db.connect(path)) as snapshot:
            live.backup(snapshot)
            snapshot.execute("PRAGMA journal_mode = DELETE")
            snapshot.execute("DELETE FROM sessions")
        if path.stat().st_size > MAX_BACKUP_BYTES:
            raise HTTPException(413, "数据库超过在线备份的 256 MiB 文件上限")
    except BaseException:
        directory.cleanup()
        raise
    date = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return FileResponse(
        path,
        media_type="application/vnd.sqlite3",
        filename=f"relationship-{date}.sqlite",
        background=BackgroundTask(directory.cleanup),
    )


@router.post("/validate")
async def validate(request: Request):
    return await _upload(request, restore=False)


@router.post("/restore", status_code=204)
async def restore(request: Request):
    await _upload(request, restore=True)
    return Response(status_code=204)
