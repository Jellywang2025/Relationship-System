"""审核、黄金评测和落库共用的任期、日期与行政级别派生。"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from sqlite3 import Connection

from fastapi import HTTPException

from backend.records_models import current_month, month_index, normalize_month, normalize_short_name

RANK_LABELS = (
    "科员",
    "副乡科级",
    "正乡科级",
    "副县处级",
    "正县处级",
    "副厅局级",
    "正厅局级",
    "副省部级",
    "正省部级",
    "副国级",
    "正国级",
)
EXPLICIT_RANK = re.compile(r"[（(](?:职级[：:]?)?(" + "|".join(RANK_LABELS) + r")[）)]")
PRIMARY_ROLES = {"top_leader", "deputy_leader", "dept_head"}


def year_month(index: int) -> int:
    year, month = divmod(index, 12)
    return year * 100 + month + 1


@dataclass(frozen=True, slots=True)
class Period:
    start: int
    end: int

    @property
    def months(self) -> int:
        return self.end - self.start + 1

    def intersect(self, other: "Period") -> "Period | None":
        start, end = max(self.start, other.start), min(self.end, other.end)
        return Period(start, end) if start <= end else None


def window(row: dict, evaluation_month: int) -> Period | None:
    start = row["start_ym"]
    end = evaluation_month if row["is_current"] else row["end_ym"]
    if start is None or end is None or start > end:
        return None
    return Period(month_index(start), month_index(end))


def normalized_dates(row: dict) -> dict:
    result = {}
    for side, last in (("start", 1), ("end", 12)):
        value, precision = normalize_month(
            row.get(f"{side}_ym"),
            row.get(f"{side}_precision") or row.get("date_precision"),
            last=last,
        )
        result[f"{side}_ym"] = value
        result[f"{side}_precision"] = precision
    return result


def rank_suggestion(
    row: dict, org: dict | None, reference: str, *, action: str | None = None
) -> int:
    """只有可定位的明示级别、参考表或标准机构职务才提供建议。"""
    if row["record_kind"] != "employment":
        return 0
    title = row["title"]
    for text in (title, row.get("source_quote") or ""):
        pattern = (
            EXPLICIT_RANK if text == title else re.compile(re.escape(title) + EXPLICIT_RANK.pattern)
        )
        if match := pattern.search(text):
            return RANK_LABELS.index(match[1]) + 1
    if row["is_acting"] or action in {"挂职", "借调", "代市长"}:
        return 0
    try:
        mapping = json.loads(reference)
    except ValueError:
        mapping = {}
    if isinstance(mapping, dict):
        catalog = mapping.get("organizations")
        if org is None and isinstance(catalog, list) and row.get("raw_org_name"):
            raw = normalize_short_name(row["raw_org_name"])
            matches = []
            for entry in catalog:
                if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                    continue
                aliases = entry.get("aliases")
                names = [entry["name"], *(aliases if isinstance(aliases, list) else [])]
                if raw in {normalize_short_name(name) for name in names if isinstance(name, str)}:
                    matches.append(entry)
            if len(matches) > 1:
                return 0
            if len(matches) == 1:
                org = matches[0]
        if isinstance(mapping.get("ranks"), dict):
            mapping = mapping["ranks"]
        name = org["name"] if org else row.get("raw_org_name")
        entries = mapping.get(name)
        rank = entries.get(title) if isinstance(entries, dict) else None
        if type(rank) is int and 0 <= rank <= 11:
            return rank
    if title in {"科员", "正科级", "副科级", "正处级", "副处级"}:
        return {"科员": 1, "正科级": 3, "副科级": 2, "正处级": 5, "副处级": 4}[title]
    if title in RANK_LABELS:
        return RANK_LABELS.index(title) + 1
    level = org.get("admin_level") if org else None
    if type(level) is int and 0 < level <= 11:
        if row["role_type"] in {"top_leader", "dept_head"}:
            return level
        if row["role_type"] == "deputy_leader":
            return max(0, level - 1)
    return 0


@dataclass(slots=True)
class TenureGroup:
    rows: list[dict]
    common: Period | None
    extent: Period | None
    rank: int
    needs_review: bool = False


def certain_period(row: dict, period: Period | None) -> Period | None:
    if not period:
        return None
    first = period.start + (11 if row["start_precision"] == "year" else 0)
    last = period.end - (11 if row["end_precision"] == "year" and not row["is_current"] else 0)
    return Period(first, last) if first <= last else None


def derive_groups(rows: list[dict], evaluation_month: int) -> list[TenureGroup]:
    """自动聚合有共同任职期的岗位，识别年份擦边和链式重叠。"""
    groups: list[TenureGroup] = []
    eligible = sorted(
        ((row, window(row, evaluation_month)) for row in rows),
        key=lambda entry: (
            entry[0]["start_ym"] or 0,
            -(entry[0]["end_ym"] or 999912),
            -entry[0]["rank_level"],
            entry[0]["id"],
        ),
    )
    for row, period in eligible:
        if row["record_kind"] != "employment":
            continue
        if row.get("group_split"):
            period = None
        certain = certain_period(row, period)
        matches = []
        uncertain = []
        for group in groups:
            if not period or not group.extent:
                continue
            shared = certain.intersect(group.common) if certain and group.common else None
            marked = row["is_concurrent"] or any(member["is_concurrent"] for member in group.rows)
            same_assignment = (
                marked
                and period == group.extent
                and all(period == window(member, evaluation_month) for member in group.rows)
            )
            if (shared and shared.months > 1) or same_assignment:
                matches.append((group, shared))
            elif (possible := group.extent.intersect(period)) and possible.months > 1:
                uncertain.append(group)
        if len(matches) == 1 and not uncertain:
            group, shared = matches[0]
            assert period is not None and group.extent is not None
            group.extent = Period(
                min(period.start, group.extent.start), max(period.end, group.extent.end)
            )
            group.rows.append(row)
            group.common = shared
            group.rank = max(group.rank, row["rank_level"])
        else:
            conflicts = [group for group, _ in matches] + uncertain
            for group in conflicts:
                group.needs_review = True
            groups.append(TenureGroup([row], certain, period, row["rank_level"], bool(conflicts)))
    return groups


def refresh_groups(conn: Connection, official_ids: set[str], evaluation_month: int) -> None:
    ids = json.dumps(sorted(official_ids))
    rows_by_person = defaultdict(list)
    for row in conn.execute(
        """
        SELECT t.*, coalesce(n.region_id,
            CASE WHEN n.node_type='region' THEN n.id END) AS region_id,
            g.is_manual AS manual_group
        FROM tenures t LEFT JOIN tenure_groups g ON g.id=t.tenure_group_id
        LEFT JOIN org_nodes n ON n.id=t.org_node_id
        WHERE t.official_id IN (SELECT value FROM json_each(?))
        """,
        (ids,),
    ):
        rows_by_person[row["official_id"]].append(dict(row))
    conn.execute(
        "DELETE FROM tenure_groups WHERE is_manual=0 AND official_id IN "
        "(SELECT value FROM json_each(?))",
        (ids,),
    )
    for official_id, rows in rows_by_person.items():
        automatic = derive_groups(
            [row for row in rows if not row["manual_group"]], evaluation_month
        )
        for group in automatic:
            if len(group.rows) < 2:
                continue
            group_id = "auto-" + min(row["id"] for row in group.rows)
            conn.execute(
                "INSERT INTO tenure_groups(id, official_id) VALUES (?,?)", (group_id, official_id)
            )
            conn.executemany(
                "UPDATE tenures SET tenure_group_id=? WHERE id=?",
                [(group_id, row["id"]) for row in group.rows],
            )
    conn.execute(
        """
        DELETE FROM tenure_groups WHERE official_id IN (SELECT value FROM json_each(?))
        AND NOT EXISTS(SELECT 1 FROM tenures WHERE tenure_group_id=tenure_groups.id)
        """,
        (ids,),
    )
    conn.execute(
        """
        UPDATE tenure_groups AS g SET (start_ym,end_ym,is_current,max_rank_level,primary_region_id)=(
            SELECT min(t.start_ym),
               CASE WHEN count(t.end_ym)=count(*) THEN max(t.end_ym) END,
               max(t.is_current),
               CASE WHEN count(CASE WHEN t.record_kind='employment' THEN 1 END)>0
                    THEN coalesce(g.rank_override, max(CASE WHEN t.record_kind='employment' THEN t.rank_level END))
                    ELSE 0 END,
               CASE WHEN count(DISTINCT coalesce(n.region_id,
                   CASE WHEN n.node_type='region' THEN n.id END))=1
               THEN min(coalesce(n.region_id, CASE WHEN n.node_type='region' THEN n.id END)) END
            FROM tenures t LEFT JOIN org_nodes n ON n.id=t.org_node_id
            WHERE t.tenure_group_id=g.id
        ) WHERE g.official_id IN (SELECT value FROM json_each(?))
        """,
        (ids,),
    )
    conn.execute(
        """
        UPDATE officials SET highest_rank_level=coalesce((
            SELECT max(coalesce(g.max_rank_level, t.rank_level))
            FROM tenures t LEFT JOIN tenure_groups g ON t.tenure_group_id=g.id
            WHERE t.official_id=officials.id AND t.record_kind='employment'
        ),0) WHERE id IN (SELECT value FROM json_each(?))
        """,
        (ids,),
    )


def preview_groups(rows: list[dict]) -> None:
    """在草稿上附加派生结果，保留原始端点供审核确认。"""
    evaluation_month = current_month()
    normalized = []
    for index, row in enumerate(rows):
        try:
            item = {**row, **normalized_dates(row), "id": index}
        except HTTPException:
            continue
        start, end = item["start_ym"], evaluation_month if item["is_current"] else item["end_ym"]
        if start is not None and end is not None and start > end:
            continue
        normalized.append(item)
    for group in derive_groups(normalized, evaluation_month):
        members = [row["id"] for row in group.rows]
        for index in members:
            rows[index]["group_preview"] = {"rows": members, "max_rank_level": group.rank}
            if group.needs_review and not rows[index].get("date_warning"):
                rows[index]["date_warning"] = "任期存在不明确的重叠，请核对是否为同期兼职"
