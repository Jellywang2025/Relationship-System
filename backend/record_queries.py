import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from backend.db import read_db
from backend.record_store import SCOPE, one, register_short_name, wire
from backend.records_models import Status, current_month, month_index, normalize_short_name

router = APIRouter(prefix="/api")
RankQuery = Annotated[int | None, Query(ge=0, le=11)]
TextQuery = Annotated[str, Query(max_length=256)]

TEXT_MATCH = """
(
    instr(lower(o.name), :term) OR instr(o.name_pinyin, :compact_term) OR instr(lower(o.current_title), :term)
    OR EXISTS (SELECT 1 FROM json_each(o.aliases_json) WHERE instr(lower(short_name(value)), :short_term))
    OR EXISTS (SELECT 1 FROM json_each(p.tags_json) WHERE instr(lower(short_name(value)), :short_term))
    OR EXISTS (SELECT 1 FROM json_each(p.topics_json) WHERE instr(lower(short_name(value)), :short_term))
    OR instr(lower(p.family_notes), :term) OR instr(lower(p.business_notes), :term)
    OR EXISTS (
        SELECT 1 FROM research_notes n WHERE n.official_id=o.id AND instr(lower(n.content_md), :term)
    )
    OR EXISTS (
        SELECT 1 FROM tenures t LEFT JOIN org_nodes org ON t.org_node_id=org.id
        WHERE t.official_id=o.id AND (
            instr(lower(t.title), :term) OR instr(lower(t.raw_org_name), :term) OR instr(lower(org.name), :term)
            OR EXISTS (SELECT 1 FROM org_aliases a WHERE a.org_node_id=org.id AND instr(lower(short_name(a.alias_name)), :short_term))
        )
    )
)
"""


@router.get("/search")
def search(
    request: Request,
    q: TextQuery = "",
    status: Status | None = None,
    min_rank: RankQuery = None,
    max_rank: RankQuery = None,
    hometown_region_id: TextQuery = "",
    tag: TextQuery = "",
    topic: TextQuery = "",
):
    if min_rank is not None and max_rank is not None and min_rank > max_rank:
        raise HTTPException(422, "行政级别区间无效")
    parameters: dict[str, str | int | None] = {}
    conditions: list[str] = []
    if term := q.strip().lower():
        conditions.append(TEXT_MATCH)
        parameters.update(
            term=term,
            compact_term="".join(term.split()),
            short_term=normalize_short_name(term) or None,
        )
    for name, value, condition in (
        ("status", status, "o.current_status=:status"),
        ("min_rank", min_rank, "o.highest_rank_level>=:min_rank"),
        ("max_rank", max_rank, "o.highest_rank_level<=:max_rank"),
        ("hometown", hometown_region_id or None, "o.hometown_region_id=:hometown"),
        (
            "tag",
            normalize_short_name(tag) or None,
            "EXISTS (SELECT 1 FROM json_each(p.tags_json) WHERE short_name(value)=:tag)",
        ),
        (
            "topic",
            normalize_short_name(topic) or None,
            "EXISTS (SELECT 1 FROM json_each(p.topics_json) WHERE short_name(value)=:topic)",
        ),
    ):
        if value is not None:
            conditions.append(condition)
            parameters[name] = value
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    with read_db(request) as conn:
        register_short_name(conn)
        rows = conn.execute(
            """
            SELECT o.id, o.name, o.aliases_json, o.current_status, o.current_title,
                   o.highest_rank_level, o.hometown_region_id, h.name AS hometown_name,
                   coalesce(p.tags_json,'[]') AS tags_json, coalesce(p.topics_json,'[]') AS topics_json
            FROM officials o LEFT JOIN official_research p ON p.official_id=o.id
            LEFT JOIN org_nodes h ON h.id=o.hometown_region_id
            """
            + where
            + " ORDER BY o.name, o.id",
            parameters,
        )
        return {"items": [wire(row) for row in rows]}


def union_months(intervals: list[tuple[int, int]]) -> int:
    total = 0
    previous_end = -1
    for start, end in sorted(intervals):
        total += max(0, end - max(start, previous_end + 1) + 1)
        previous_end = max(end, previous_end)
    return total


@router.get("/timeline")
def timeline(
    request: Request,
    org_id: TextQuery,
    start_ym: int,
    end_ym: int,
    include_descendants: bool = False,
):
    if month_index(start_ym) > month_index(end_ym):
        raise HTTPException(422, "查询结束年月早于开始年月")
    assessed = current_month()
    with read_db(request) as conn:
        one(conn, "SELECT id FROM org_nodes WHERE id=?", (org_id,), "机构不存在")
        if include_descendants:
            scope = SCOPE
            where = "t.org_node_id IN (SELECT id FROM scope)"
        else:
            scope = ""
            where = "t.org_node_id=:org_id"
        rows = conn.execute(
            scope
            + """
            SELECT o.id AS official_id, o.name, t.id, t.title, t.rank_level, t.org_node_id,
                   org.name AS org_name, t.start_ym, t.end_ym, t.is_current,
                   t.start_precision, t.end_precision, t.date_precision,
                   max(t.start_ym,:start_ym) AS overlap_start_ym,
                   min(CASE WHEN t.is_current=1 THEN :assessed ELSE t.end_ym END,:end_ym) AS overlap_end_ym
            FROM tenures t JOIN officials o ON o.id=t.official_id
            JOIN org_nodes org ON org.id=t.org_node_id
            WHERE """
            + where
            + """
              AND t.record_kind='employment' AND t.start_ym<=:end_ym
              AND CASE WHEN t.is_current=1 THEN :assessed ELSE t.end_ym END>=:start_ym
            ORDER BY o.name, o.id, t.start_ym, t.id
            """,
            {
                "org_id": org_id,
                "scope_ids": json.dumps([org_id]),
                "start_ym": start_ym,
                "end_ym": end_ym,
                "assessed": assessed,
            },
        )
        people: dict[str, dict] = {}
        periods: dict[str, list[tuple[int, int]]] = {}
        for row in rows:
            detail = dict(row)
            official_id = detail.pop("official_id")
            name = detail.pop("name")
            result = people.setdefault(
                official_id,
                {
                    "id": official_id,
                    "official_id": official_id,
                    "name": name,
                    "tenures": [],
                },
            )
            start = month_index(detail["overlap_start_ym"])
            end = month_index(detail["overlap_end_ym"])
            detail["is_current"] = bool(detail["is_current"])
            detail["overlap_months"] = end - start + 1
            result["tenures"].append(detail)
            periods.setdefault(official_id, []).append((start, end))
        for identifier, person in people.items():
            person["overlap_months"] = union_months(periods[identifier])
        return {"items": list(people.values())}
