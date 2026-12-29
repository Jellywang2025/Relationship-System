import json
import logging
import math
import os
import sqlite3
from dataclasses import dataclass, field
from hashlib import sha256
from threading import Event, Lock, Thread
from time import time

import httpx
from fastapi import FastAPI

from backend.db import Database
from backend.ingestion_extract import extract
from backend.ingestion_sources import CollectionError, Pace, Source, WikipediaBackoff, collect
from backend.outbound import OutboundURLRejected
from backend.records_models import new_id, now
from backend.settings import read_runtime_settings

logger = logging.getLogger(__name__)


@dataclass
class QueueWorker:
    pace: Pace
    lock: Lock = field(default_factory=Lock)
    wake: Event = field(default_factory=Event)
    stopping: Event = field(default_factory=Event)


def new_worker() -> QueueWorker:
    try:
        seconds = float(os.getenv("APP_INGESTION_INTERVAL_SECONDS", "1.5"))
        if not math.isfinite(seconds) or not 0 <= seconds <= 60:
            raise ValueError
    except ValueError:
        raise RuntimeError("采集请求间隔必须为 0 至 60 秒") from None
    return QueueWorker(Pace(seconds))


def snapshot(
    conn: sqlite3.Connection, source: Source, *, url: str | None = None, note: str | None = None
) -> str:
    identifier = new_id()
    conn.execute(
        """
        INSERT INTO source_documents
          (id, source_type, source_url, external_id, raw_text, source_note, fetched_at, content_sha256)
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            identifier,
            source.source_type,
            source.source_url or url,
            source.external_id,
            source.raw_text,
            note,
            now(),
            sha256(source.raw_text.encode("utf-8")).hexdigest(),
        ),
    )
    return identifier


def finish(
    database: Database,
    identifier: str,
    status: str,
    *,
    error: str | None = None,
    draft: str | None = None,
    display_name: str | None = None,
    candidates: list[dict[str, str]] | None = None,
    paste_url: str | None = None,
    wiki_delay: float | None = None,
) -> None:
    with database.write() as conn:
        if wiki_delay is not None:
            conn.execute(
                "UPDATE ingestion_limits SET wiki_not_before=max(wiki_not_before,?) WHERE id=1",
                (time() + wiki_delay,),
            )
        conn.execute(
            """
            UPDATE ingestion_tasks SET status=?, error_message=?, draft_json=?,
                display_name=coalesce(?,display_name), candidates_json=?, paste_url=?,
                revision=revision+1, updated_at=?
            WHERE id=? AND status IN ('fetching','extracting')
            """,
            (
                status,
                error,
                draft,
                display_name,
                json.dumps(candidates or [], ensure_ascii=False),
                paste_url,
                now(),
                identifier,
            ),
        )


def task_step(database: Database, worker: QueueWorker) -> bool:
    with database.write() as conn:
        task = conn.execute(
            """
            SELECT id, input_name, input_url, input_hint, source_doc_id FROM ingestion_tasks
            WHERE status IN ('queued','fetching','extracting') AND (
                source_doc_id IS NOT NULL OR input_url GLOB 'https://baike.baidu.com[/:]*'
                OR (SELECT wiki_not_before FROM ingestion_limits WHERE id=1) <= ?
            ) ORDER BY created_at, rowid LIMIT 1
            """,
            (time(),),
        ).fetchone()
        if task is None:
            return False
        identifier = task["id"]
        source_id = task["source_doc_id"]
        conn.execute(
            "UPDATE ingestion_tasks SET status=?, updated_at=? WHERE id=?",
            ("extracting" if source_id else "fetching", now(), identifier),
        )
    try:
        with database.read() as conn:
            settings = read_runtime_settings(conn)
            source = (
                conn.execute(
                    "SELECT raw_text FROM source_documents WHERE id=?", (source_id,)
                ).fetchone()
                if source_id
                else None
            )
        if source is None:
            collected = collect(
                settings,
                worker.pace,
                task["input_name"],
                task["input_url"],
                task["input_hint"],
            )
            if collected.candidates:
                finish(
                    database, identifier, "disambiguation_required", candidates=collected.candidates
                )
                return True
            if collected.paste_url:
                finish(
                    database,
                    identifier,
                    "manual_paste_required",
                    paste_url=collected.paste_url,
                    error="百度百科未提供可读取的公开正文，请打开词条复制履历",
                )
                return True
            if collected.source is None:
                raise CollectionError("来源未返回可解析的原文")
            with database.write() as conn:
                source_id = snapshot(conn, collected.source)
                conn.execute(
                    """
                    UPDATE ingestion_tasks SET status='extracting', source_doc_id=?, updated_at=?
                    WHERE id=?
                    """,
                    (source_id, now(), identifier),
                )
            raw_text = collected.source.raw_text
        else:
            raw_text = source["raw_text"]
        result = extract(settings, raw_text, worker.pace)
        if result.draft is None:
            finish(database, identifier, "failed", error=result.error)
        else:
            finish(
                database,
                identifier,
                "pending_review",
                draft=result.draft.model_dump_json(),
                display_name=result.draft.official.name,
            )
    except WikipediaBackoff as exc:
        finish(database, identifier, "failed", error=str(exc), wiki_delay=exc.seconds)
    except (CollectionError, OutboundURLRejected) as exc:
        finish(database, identifier, "failed", error=str(exc))
    except (httpx.HTTPError, TypeError, ValueError, AttributeError, KeyError, OSError):
        finish(database, identifier, "failed", error="采集或解析服务返回异常，可重试或提交原文")
    return True


def process_next(app: FastAPI) -> bool:
    """处理一条已持久化的采集任务。单消费者与备份恢复串行协调。"""
    database: Database = app.state.database
    worker: QueueWorker = app.state.ingestion_worker
    with worker.lock, database.activity():
        return task_step(database, worker)


def recover_tasks(database: Database) -> None:
    with database.write() as conn:
        conn.execute(
            """
            UPDATE ingestion_tasks SET status='queued', revision=revision+1, updated_at=?
            WHERE status IN ('fetching','extracting')
            """,
            (now(),),
        )


def run_worker(app: FastAPI, worker: QueueWorker) -> None:
    while not worker.stopping.is_set():
        worker.wake.clear()
        try:
            if process_next(app):
                continue
        except sqlite3.Error:
            # 外部内容、请求地址和凭据不进入异常日志。
            logger.warning("采集队列暂时无法访问数据库，将重新检查中断任务")
            if worker.stopping.wait(2):
                break
            try:
                recover_tasks(app.state.database)
            except sqlite3.Error:
                continue
        worker.wake.wait(1)


def start_worker(app: FastAPI) -> Thread:
    worker: QueueWorker = app.state.ingestion_worker
    worker.stopping.clear()
    thread = Thread(target=run_worker, args=(app, worker), name="ingestion-worker", daemon=True)
    thread.start()
    return thread


def stop_worker(worker: QueueWorker, thread: Thread) -> None:
    worker.stopping.set()
    worker.wake.set()
    # 状态已写入 SQLite。关闭时仍在进行的任务由下次启动恢复。
    thread.join(timeout=2)
