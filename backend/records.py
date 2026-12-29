"""审核写入和派生触发共用入口，调用方拥有事务。"""

import sqlite3
from importlib import import_module
from typing import Protocol, cast
from urllib.parse import urlsplit

from fastapi import HTTPException
from pypinyin import Style, lazy_pinyin

from backend.record_store import encode, one, save, wire
from backend.records_models import (
    ArchiveInput,
    OfficialInput,
    ResearchInput,
    ResearchPreconditions,
    TenureInput,
    current_month,
    new_id,
    normalize_month,
    now,
    parse,
)

TENURE_FLAGS = ("is_current", "is_concurrent", "is_acting", "is_manually_edited")


class RelationEngine(Protocol):
    def recompute(self, conn: sqlite3.Connection, official_ids: set[str]) -> None: ...


def facts_changed(conn: sqlite3.Connection, official_ids: set[str]) -> None:
    if not official_ids:
        return
    for identifier in official_ids:
        refresh_groups(conn, identifier)
    try:
        engine = cast(RelationEngine, import_module("backend.relations"))
    except ModuleNotFoundError as exc:
        if exc.name != "backend.relations":
            raise
    else:
        engine.recompute(conn, official_ids)


def refresh_groups(conn: sqlite3.Connection, official_id: str) -> None:
    conn.execute(
        """
        DELETE FROM tenure_groups WHERE official_id=? AND is_manual=1
        AND NOT EXISTS(SELECT 1 FROM tenures WHERE tenure_group_id=tenure_groups.id)
        """,
        (official_id,),
    )
    conn.execute(
        """
        UPDATE tenure_groups AS g SET (start_ym,end_ym,is_current,max_rank_level,primary_region_id)=(
            SELECT min(t.start_ym),
               CASE WHEN count(t.end_ym)=count(*) THEN max(t.end_ym) END,
               max(t.is_current),
               coalesce(
                 CASE WHEN count(CASE WHEN t.record_kind='employment' THEN 1 END)>0
                      THEN coalesce(g.rank_override, max(CASE WHEN t.record_kind='employment' THEN t.rank_level END))
                 END, 0
               ),
               CASE WHEN count(DISTINCT coalesce(n.region_id,
                   CASE WHEN n.node_type='region' THEN n.id END))=1
               THEN min(coalesce(n.region_id, CASE WHEN n.node_type='region' THEN n.id END)) END
            FROM tenures t LEFT JOIN org_nodes n ON n.id=t.org_node_id
            WHERE t.tenure_group_id=g.id
        ) WHERE g.official_id=? AND g.is_manual=1
        """,
        (official_id,),
    )
    conn.execute(
        """
        UPDATE officials SET highest_rank_level=coalesce((
            SELECT max(coalesce(g.max_rank_level, t.rank_level))
            FROM tenures t LEFT JOIN tenure_groups g ON t.tenure_group_id=g.id
            WHERE t.official_id=? AND t.record_kind='employment'
        ),0) WHERE id=?
        """,
        (official_id, official_id),
    )


def official_row(conn: sqlite3.Connection, identifier: str) -> dict:
    return wire(one(conn, "SELECT * FROM officials WHERE id=?", (identifier,), "人物档案不存在"))


def region_ref(conn: sqlite3.Connection, region_id: str | None) -> None:
    if region_id is not None:
        one(
            conn,
            "SELECT id FROM org_nodes WHERE id=? AND node_type='region'",
            (region_id,),
            "行政区划不存在",
        )


def write_profile(
    conn: sqlite3.Connection,
    identifier: str,
    changes: dict,
    *,
    existing: dict | None = None,
) -> None:
    fields = OfficialInput.model_fields
    data = parse(
        OfficialInput,
        {
            **{k: v for k, v in (existing or {}).items() if k in fields},
            **changes,
        },
    )
    region_ref(conn, data.hometown_region_id)
    birth_precision = data.birth_precision
    if "birth_ym" in changes and "birth_precision" not in changes:
        birth_precision = None
    birth, precision = normalize_month(data.birth_ym, birth_precision, last=1)
    if birth is not None and precision == "year":
        birth -= 1
    profile = data.model_dump()
    if existing is None or data.aliases != existing["aliases"]:
        profile["aliases"] = list(dict.fromkeys(data.aliases))
    values = encode(profile, "aliases", "education")
    values.update(
        birth_ym=birth,
        birth_precision=precision,
        updated_at=now(),
        name_pinyin=" ".join(
            "".join(lazy_pinyin(name, style=Style.NORMAL)).casefold()
            for name in (data.name, *profile["aliases"])
        ),
    )
    if existing is None:
        values["created_at"] = values["updated_at"]
    save(conn, "officials", identifier, values, update=existing is not None)


def write_research(
    conn: sqlite3.Connection,
    identifier: str,
    changes: dict,
    *,
    expected: ResearchPreconditions | None = None,
) -> None:
    row = conn.execute(
        "SELECT * FROM official_research WHERE official_id=?", (identifier,)
    ).fetchone()
    values = (
        {k: v for k, v in wire(row).items() if k != "official_id"}
        if row
        else ResearchInput().model_dump()
    )
    if expected and any(
        values[key] != baseline for key, baseline in expected.model_dump(exclude_unset=True).items()
    ):
        raise HTTPException(409, "研判备注已被修改，请重新读取后保存")
    data = parse(ResearchInput, {**values, **changes})
    research = data.model_dump()
    for key in ("tags", "topics"):
        if research[key] != values[key]:
            research[key] = list(dict.fromkeys(research[key]))
    save(
        conn,
        "official_research",
        identifier,
        encode(research, "tags", "topics"),
        update=row is not None,
        key="official_id",
    )


def tenure_wire(row: sqlite3.Row | dict) -> dict:
    data = dict(row)
    data.update({key: bool(data[key]) for key in TENURE_FLAGS})
    return data


def tenure_row(conn: sqlite3.Connection, official_id: str, identifier: str) -> dict:
    return tenure_wire(
        one(
            conn,
            "SELECT * FROM tenures WHERE official_id=? AND id=?",
            (official_id, identifier),
            "履历记录不存在",
        )
    )


def write_tenure(
    conn: sqlite3.Connection,
    official_id: str,
    identifier: str,
    changes: dict,
    *,
    existing: dict | None = None,
    manual: bool = False,
) -> None:
    merged = {k: v for k, v in (existing or {}).items() if k in TenureInput.model_fields}
    if existing:
        for side in ("start", "end"):
            merged[f"{side}_ym"] = existing[f"raw_{side}_ym"]
            if f"{side}_ym" in changes or "date_precision" in changes:
                merged[f"{side}_precision"] = None
        merged["date_precision"] = None
    data = parse(TenureInput, {**merged, **changes})
    start, start_precision = normalize_month(
        data.start_ym,
        data.start_precision or data.date_precision,
        last=1,
    )
    end, end_precision = normalize_month(
        data.end_ym, data.end_precision or data.date_precision, last=12
    )
    effective_end = current_month() if data.is_current else end
    if data.is_current and end is not None:
        raise HTTPException(422, "在任履历不应填写结束年月")
    if start is not None and effective_end is not None and start > effective_end:
        raise HTTPException(422, "履历结束年月早于开始年月")
    if data.org_node_id:
        one(conn, "SELECT id FROM org_nodes WHERE id=?", (data.org_node_id,), "机构不存在")
    if data.tenure_group_id:
        one(
            conn,
            "SELECT id FROM tenure_groups WHERE official_id=? AND id=?",
            (official_id, data.tenure_group_id),
            "任期组不存在",
        )
    if data.source_doc_id:
        one(
            conn,
            "SELECT id FROM source_documents WHERE official_id=? AND id=?",
            (official_id, data.source_doc_id),
            "原始资料不存在",
        )
    values = data.model_dump()
    values.update(
        official_id=official_id,
        start_ym=start,
        end_ym=end,
        raw_start_ym=data.start_ym,
        raw_end_ym=data.end_ym,
        start_precision=start_precision,
        end_precision=end_precision,
        date_precision="year"
        if "year" in (start_precision, end_precision)
        else "month"
        if "month" in (start_precision, end_precision)
        else "unknown",
        is_manually_edited=manual or bool(existing and existing["is_manually_edited"]),
    )
    save(conn, "tenures", identifier, values, update=existing is not None)


def append_source(
    conn: sqlite3.Connection,
    official_id: str,
    payload: dict,
    *,
    identifier: str | None = None,
) -> dict:
    data = parse(ArchiveInput, payload)
    if not data.raw_text.strip():
        raise HTTPException(422, "原始资料不能为空")
    if data.source_url:
        try:
            url = urlsplit(data.source_url)
            valid = url.scheme in {"https", "http"} and url.hostname and url.username is None
        except ValueError:
            valid = False
        if not valid or any(char.isspace() or ord(char) < 32 for char in data.source_url):
            raise HTTPException(422, "来源链接格式不正确")
    identifier = identifier or new_id()
    values = {**data.model_dump(), "official_id": official_id}
    previous = conn.execute("SELECT * FROM source_documents WHERE id=?", (identifier,)).fetchone()
    if previous:
        if any(previous[key] != value for key, value in values.items()):
            raise HTTPException(409, "原始资料已存在且内容不同")
        return dict(previous)
    values["fetched_at"] = now()
    save(conn, "source_documents", identifier, values, update=False)
    return {"id": identifier, **values}


def apply_facts(conn: sqlite3.Connection, *, official_id: str | None, facts: dict) -> str:
    """保存已通过审核的公开事实，更新须显式指定原有履历 ID。

    接收 official/tenures/sources，也允许公开画像字段直接放在 facts 顶层。
    sources 支持调用方提供快照 ID，tenures 可引用已归属该人物的快照。
    """
    existing = official_row(conn, official_id) if official_id else None
    identifier = official_id or new_id()
    public = {
        key: value
        for key, value in facts.get("official", facts).items()
        if key in OfficialInput.model_fields
    }
    if public or existing is None:
        write_profile(conn, identifier, public, existing=existing)
    source_doc_id = facts.get("source_doc_id")
    if source_doc_id:
        document = one(
            conn,
            "SELECT official_id FROM source_documents WHERE id=?",
            (source_doc_id,),
            "原始资料不存在",
        )
        if document["official_id"] not in (None, identifier):
            raise HTTPException(409, "原始资料已归属另一位人物")
        conn.execute(
            "UPDATE source_documents SET official_id=? WHERE id=? AND official_id IS NULL",
            (identifier, source_doc_id),
        )
    for incoming in facts.get("sources", ()):
        append_source(
            conn,
            identifier,
            {k: v for k, v in incoming.items() if k in ArchiveInput.model_fields},
            identifier=incoming.get("id"),
        )
    for incoming in facts.get("tenures", ()):
        payload = {k: v for k, v in incoming.items() if k in TenureInput.model_fields}
        tenure_id = incoming.get("id")
        row = (
            conn.execute("SELECT * FROM tenures WHERE id=?", (tenure_id,)).fetchone()
            if tenure_id
            else None
        )
        previous = tenure_wire(row) if row is not None else None
        if previous and previous["official_id"] != identifier:
            raise HTTPException(409, "履历已归属另一位人物")
        if previous and previous["is_manually_edited"]:
            raise HTTPException(409, "人工修订的履历请在档案中核对后维护")
        if previous and previous["tenure_group_id"]:
            group = one(
                conn,
                "SELECT is_manual FROM tenure_groups WHERE id=?",
                (previous["tenure_group_id"],),
            )
            if group["is_manual"]:
                payload.pop("tenure_group_id", None)
        old_quote = previous["source_quote"] if previous else None
        quote = payload.get("source_quote", old_quote)
        if quote is not None and not isinstance(quote, str):
            raise HTTPException(422, "原文摘录格式不正确")
        quote_changed = quote != old_quote
        if source_doc_id and (previous is None or quote_changed):
            payload.setdefault("source_doc_id", source_doc_id)
        if quote and (quote_changed or "source_doc_id" in payload):
            reference = payload.get("source_doc_id")
            if not reference:
                raise HTTPException(422, "审核原文摘录需要指定来源")
            document = one(
                conn,
                "SELECT raw_text FROM source_documents WHERE id=? AND official_id=?",
                (reference, identifier),
                "原始资料不存在",
            )
            if quote not in document["raw_text"]:
                raise HTTPException(422, "原文摘录与指定来源不匹配")
        write_tenure(conn, identifier, tenure_id or new_id(), payload, existing=previous)
    facts_changed(conn, {identifier})
    return identifier
