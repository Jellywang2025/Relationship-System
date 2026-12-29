import re
import sqlite3
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field

from backend.ingestion_extract import (
    Evidence,
    Extraction,
    covers_dates,
    date_value,
    education_quote_supported,
    profile_quote_supported,
    proposal,
)
from backend.ingestion_sources import hint_score
from backend.record_orgs import add_alias, write_org
from backend.record_routes import write_group
from backend.record_store import affected_officials, one, register_short_name, wire
from backend.records import apply_facts, facts_changed, official_row, region_ref
from backend.records_models import (
    Education,
    GroupInput,
    Input,
    Name,
    OrgInput,
    Rank,
    Status,
    TenureInput,
    new_id,
    normalize_month,
    normalize_short_name,
    now,
)
from backend.relations_tenure import preview_groups, rank_suggestion

STATUS_WORDS = {
    "active": ("现任", "至今", "目前任"),
    "retired": ("退休", "离休"),
    "transferred": ("调离", "调任"),
    "investigated": ("调查", "双开", "开除党籍", "开除公职"),
    "deceased": ("逝世", "去世"),
}


class PortraitValues(Input):
    gender: Name | None = None
    ethnicity: Name | None = None
    hometown_region_id: Name | None = None
    education: Annotated[list[Education], Field(max_length=100)] | None = None


class ReviewProfile(PortraitValues):
    name: Name
    birth_ym: int | None = None
    current_status: Status | None = None


class ProfileValues(PortraitValues):
    birth_ym: int | None = None
    current_status: Status | None = None


class ProfileEvidence(Input):
    gender_quote: Evidence | None = None
    ethnicity_quote: Evidence | None = None
    hometown_text: Name | None = None
    hometown_quote: Evidence | None = None
    education_quotes: Annotated[list[Evidence | None], Field(max_length=100)] = Field(
        default_factory=list
    )


class ReviewTenure(TenureInput):
    remember_alias: bool = False
    new_org: OrgInput | None = None
    confirm_date_evidence: bool = False
    confirm_role_change: bool = False
    expected_rank_level: Rank | None = None
    confirm_rank_change: bool = False


class ReviewGroup(Input):
    rows: Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1, max_length=100)]
    rank_override: Annotated[int, Field(ge=0, le=11)] | None = None


class Commit(Input):
    revision: Annotated[int, Field(ge=0)]
    official_id: Name | None = None
    decision: Literal["merge", "new"] | None = None
    official: ReviewProfile | None = None
    expected_profile: ProfileValues | None = None
    profile_evidence: ProfileEvidence | None = None
    tenures: Annotated[list[ReviewTenure], Field(max_length=100)] | None = None
    groups: Annotated[list[ReviewGroup], Field(max_length=100)] = Field(default_factory=list)


def matches(conn: sqlite3.Connection, name: str, task: dict, source: dict) -> list[dict]:
    register_short_name(conn)
    candidates = conn.execute(
        """
        SELECT o.id, o.name, o.birth_ym, o.birth_precision, o.current_status, r.name AS hometown,
               o.gender, o.ethnicity, o.hometown_region_id, o.education_json
        FROM officials o LEFT JOIN org_nodes r ON r.id=o.hometown_region_id
        WHERE o.id=? OR short_name(o.name)=? OR EXISTS (
            SELECT 1 FROM json_each(o.aliases_json) a WHERE short_name(a.value)=?
        ) OR EXISTS (
            SELECT 1 FROM source_documents s
            WHERE s.official_id=o.id AND s.source_type='wikipedia' AND s.external_id=?
        ) ORDER BY o.name, o.id
        """,
        (
            task["target_official_id"],
            normalize_short_name(name),
            normalize_short_name(name),
            source.get("external_id") if source.get("source_type") == "wikipedia" else None,
        ),
    )
    people = [
        {
            **wire(person),
            "recent_tenures": [
                dict(row)
                for row in conn.execute(
                    """
                SELECT start_ym, end_ym, is_current, title, raw_org_name FROM tenures
                WHERE official_id=? ORDER BY start_ym DESC, id LIMIT 2
                """,
                    (person["id"],),
                )
            ],
        }
        for person in candidates
    ]
    return sorted(
        people,
        key=lambda person: (
            person["id"] != task["target_official_id"],
            -hint_score(
                task["input_hint"],
                person["hometown"],
                person["birth_ym"],
                *person["recent_tenures"],
            ),
        ),
    )


def hometown_choices(conn: sqlite3.Connection, raw_name: str | None) -> list[dict]:
    if not raw_name or not (name := normalize_short_name(raw_name)):
        return []
    register_short_name(conn)
    return [
        dict(row)
        for row in conn.execute(
            """
            WITH RECURSIVE regions(id, parent_id, name) AS (
                SELECT id, parent_id, short_name(name) FROM org_nodes WHERE node_type='region'
            ), labels(id, parent_id, name) AS (
                SELECT id, parent_id, name FROM regions
                UNION ALL
                SELECT id, parent_id, substr(name, 1, length(name) - 1) FROM regions
                WHERE length(name) > 1 AND substr(name, -1) IN ('省', '市', '县', '区')
            ), paths(id, parent_id, name) AS (
                SELECT id, parent_id, name FROM labels
                UNION ALL
                SELECT child.id, parent.parent_id, parent.name || child.name
                FROM paths child JOIN labels parent ON parent.id=child.parent_id
            )
            SELECT id, name FROM org_nodes WHERE node_type='region' AND (
                id IN (SELECT id FROM paths WHERE name=?) OR id IN (
                    SELECT org_node_id FROM org_aliases WHERE short_name(alias_name)=?
                )
            ) ORDER BY name, id
            """,
            (name, name),
        )
    ]


def org_choices(
    conn: sqlite3.Connection, raw_name: str | None
) -> tuple[dict | None, list[dict], bool]:
    if not raw_name or not (name := normalize_short_name(raw_name)):
        return None, [], False
    register_short_name(conn)
    exact = conn.execute(
        """
        SELECT id, name, admin_level, node_type FROM org_nodes WHERE short_name(name)=?
        UNION SELECT o.id, o.name, o.admin_level, o.node_type
          FROM org_aliases a JOIN org_nodes o ON o.id=a.org_node_id
          WHERE short_name(a.alias_name)=?
        ORDER BY name, id
        """,
        (name, name),
    ).fetchall()
    if len(exact) == 1:
        return dict(exact[0]), [], False
    if exact:
        return None, [{k: row[k] for k in ("id", "name", "admin_level")} for row in exact], True
    similar = conn.execute(
        """
        SELECT id, name FROM org_nodes
        WHERE length(?) >= 3 AND instr(short_name(name), ?) > 0
        ORDER BY length(name), name, id LIMIT 5
        """,
        (name, name),
    )
    return None, list(map(dict, similar)), False


def date_warning(row: TenureInput) -> str | None:
    try:
        start, sp = normalize_month(row.start_ym, row.start_precision, last=1)
        end, ep = normalize_month(row.end_ym, row.end_precision, last=12)
    except HTTPException:
        return "日期格式不正确"
    if start is not None and end is not None and start > end:
        return "结束日期早于开始日期"
    if sp == "year" or ep == "year":
        return "有日期只精确到年份"
    if start is None or (end is None and not row.is_current):
        return "有日期或结束状态未明确"
    return None


def tenure_change(
    conn: sqlite3.Connection,
    official_id: str | None,
    row: TenureInput,
    *,
    consider_role: bool = False,
    expected_rank: int | None = None,
    confirm_rank: bool = False,
) -> tuple[str, str | None, int | None]:
    if not official_id:
        return "added", None, None
    start, precision = normalize_month(
        row.start_ym, row.start_precision or row.date_precision, last=1
    )
    register_short_name(conn)
    old = conn.execute(
        """
        SELECT id, end_ym, is_current, is_manually_edited, org_node_id, source_quote,
            role_type, explicit_principal_name, rank_level FROM tenures
        WHERE official_id=? AND record_kind=? AND title=? AND start_ym IS ? AND start_precision=?
          AND ((org_node_id IS NOT NULL AND org_node_id=?)
            OR ((org_node_id IS NULL OR ? IS NULL)
              AND (CASE WHEN raw_org_name IS NOT NULL THEN short_name(raw_org_name) END) IS ?))
        ORDER BY id LIMIT 2
        """,
        (
            official_id,
            row.record_kind,
            row.title,
            start,
            precision,
            row.org_node_id,
            row.org_node_id,
            normalize_short_name(row.raw_org_name) if row.raw_org_name else None,
        ),
    ).fetchall()
    if len(old) > 1:
        return "ambiguous", None, None
    if not old:
        return "added", None, None
    previous = old[0]
    old_rank = previous["rank_level"]
    if start is None and row.source_quote != previous["source_quote"]:
        return "ambiguous", None, None
    if expected_rank is not None and old_rank != expected_rank:
        return "conflict", None, old_rank
    rank_changed = (confirm_rank or expected_rank is not None) and old_rank != row.rank_level
    closing = row.end_ym is not None and previous["end_ym"] is None
    role_changed = consider_role and (
        row.role_type != previous["role_type"]
        or (
            "explicit_principal_name" in row.model_fields_set
            and row.explicit_principal_name != previous["explicit_principal_name"]
        )
    )
    if previous["org_node_id"] and not row.org_node_id and (closing or role_changed):
        return "unresolved_org", None, old_rank
    end, _ = normalize_month(row.end_ym, row.end_precision or row.date_precision, last=12)
    if not closing and (
        end != previous["end_ym"] or row.is_current != bool(previous["is_current"])
    ):
        return "conflict", None, old_rank
    needs_org = row.org_node_id is not None and previous["org_node_id"] is None
    if not (closing or needs_org or role_changed or rank_changed):
        return "same", None, old_rank
    if previous["is_manually_edited"]:
        return "manual", None, old_rank
    if closing:
        return "closed", previous["id"], old_rank
    change = "canonicalized" if needs_org else "role_update" if role_changed else "rank_update"
    return change, previous["id"], old_rank


def preview(conn: sqlite3.Connection, task: dict, source: dict, target: str | None) -> dict | None:
    if not task["draft_json"]:
        return None
    draft = Extraction.model_validate_json(task["draft_json"])
    profile = draft.official
    raw = source["raw_text"]
    birth = (
        date_value(profile.birth_text)
        if profile.birth_quote
        and profile.birth_quote in raw
        and profile.birth_text
        and profile.birth_text in profile.birth_quote
        and "生" in profile.birth_quote
        else None
    )
    status = (
        profile.status
        if (
            profile.status_quote
            and profile.status_quote in raw
            and any(word in profile.status_quote for word in STATUS_WORDS.get(profile.status, ()))
        )
        else None
    )
    people = matches(conn, profile.name, task, source)
    suggested_target = target or task["target_official_id"]
    reference = conn.execute("SELECT rank_reference FROM settings WHERE id=1").fetchone()[0]
    rows = []
    for extracted in draft.tenures:
        row = proposal(extracted)
        exact, choices, ambiguous = org_choices(conn, row.raw_org_name)
        if exact:
            row.org_node_id = exact["id"]
        row.rank_level = rank_suggestion(
            row.model_dump(), exact, reference, action=extracted.action, ambiguous=ambiguous
        )
        principal = extracted.principal
        supported_principal = (
            principal
            if principal
            and re.search(
                re.escape(principal) + r"(?:同志)?(?:的)?(?:专职|工作|机要)?秘书(?!长)",
                extracted.source_quote,
            )
            else None
        )
        warning = date_warning(row)
        change = None
        existing_rank = None
        if warning != "日期格式不正确":
            change, _, existing_rank = tenure_change(
                conn, suggested_target, row, consider_role=row.role_type != "other"
            )
        rows.append(
            {
                **row.model_dump(exclude={"source_doc_id", "tenure_group_id"}),
                "org_exact": {k: exact[k] for k in ("id", "name", "admin_level")}
                if exact
                else None,
                "org_choices": choices,
                "date_warning": warning,
                "change": change,
                "existing_rank_level": existing_rank,
                "principal_candidate": principal,
                "principal_supported": bool(supported_principal),
                "action": extracted.action,
            }
        )
    preview_groups(rows)
    education = profile.education or []
    return {
        "official": {
            "name": profile.name,
            "birth_ym": birth,
            "current_status": status,
            "gender": profile.gender,
            "ethnicity": profile.ethnicity,
            "hometown_region_id": None,
            "education": [row.model_dump(exclude={"source_quote"}) for row in education],
        },
        "profile_evidence": {
            "gender_quote": profile.gender_quote,
            "ethnicity_quote": profile.ethnicity_quote,
            "hometown_text": profile.hometown_text,
            "hometown_quote": profile.hometown_quote,
            "education_quotes": [row.source_quote for row in education],
        },
        "hometown_choices": hometown_choices(conn, profile.hometown_text),
        "status_candidate": profile.status if profile.status != "unknown" and not status else None,
        "birth_warning": bool(profile.birth_text and birth is None),
        "tenures": rows,
        "matches": people,
    }


def verify_portrait(
    conn: sqlite3.Connection, public: dict, evidence: ProfileEvidence, raw: str
) -> None:
    for field, label, quote in (
        ("gender", "性别", evidence.gender_quote),
        ("ethnicity", "民族", evidence.ethnicity_quote),
    ):
        if field in public and not profile_quote_supported(field, public[field], quote, raw):
            raise HTTPException(422, f"请引用明确写明{label}的原文")
    if region := public.get("hometown_region_id"):
        region_ref(conn, region)
        if (
            not evidence.hometown_text
            or not profile_quote_supported(
                "hometown", evidence.hometown_text, evidence.hometown_quote, raw
            )
            or all(
                region != choice["id"] for choice in hometown_choices(conn, evidence.hometown_text)
            )
        ):
            raise HTTPException(422, "请选择与籍贯原文相符的标准区划")
    education = public.get("education", [])
    if education and (
        len(education) != len(evidence.education_quotes)
        or any(
            not education_quote_supported(Education.model_validate(row), quote, raw)
            for row, quote in zip(education, evidence.education_quotes)
        )
    ):
        raise HTTPException(422, "请逐项引用写明院校及所填教育资料的原文")


def resolve_organization(conn: sqlite3.Connection, row: ReviewTenure) -> None:
    if row.new_org:
        if row.org_node_id:
            raise HTTPException(422, "新建机构与已有机构只能选择一项")
        if row.new_org.node_type == "region":
            raise HTTPException(422, "请在机构树中维护行政区划")
        exact, choices, _ = org_choices(conn, row.new_org.name)
        if exact or choices and any(node["name"] == row.new_org.name for node in choices):
            raise HTTPException(409, "该标准机构已存在，请选择已有机构")
        row.org_node_id = new_id()
        write_org(conn, row.org_node_id, row.new_org, update=False)
    if row.remember_alias:
        if not row.org_node_id or not row.raw_org_name:
            raise HTTPException(422, "记忆机构简称前请选择标准机构")
        one(conn, "SELECT id FROM org_nodes WHERE id=?", (row.org_node_id,), "机构不存在")
        alias = normalize_short_name(row.raw_org_name)
        if not alias:
            raise HTTPException(422, "机构简称不能为空")
        register_short_name(conn)
        if conn.execute(
            "SELECT 1 FROM org_nodes WHERE short_name(name)=? AND id<>?",
            (alias, row.org_node_id),
        ).fetchone():
            raise HTTPException(409, "该名称已是其他机构的标准名")
        add_alias(conn, row.org_node_id, alias)


def approve(conn: sqlite3.Connection, task: dict, source: dict, data: Commit) -> str:
    signature = review_signature(data)
    checks = preview(conn, task, source, data.official_id)
    if data.official is None and checks is None:
        raise HTTPException(422, "请填写人物及核对后的履历")
    profile = data.official or ReviewProfile.model_validate(checks["official"] if checks else {})
    people = matches(conn, profile.name, task, source)
    identifier = data.official_id
    if identifier:
        if data.decision != "merge":
            raise HTTPException(422, "请明确确认合并至所选档案")
        official_row(conn, identifier)
    elif (people or (checks and checks["matches"])) and data.decision != "new":
        raise HTTPException(409, "发现已有档案，请确认合并或新建独立人物")
    elif data.decision == "merge":
        raise HTTPException(422, "请选择要合并的人物档案")
    rows = data.tenures
    if rows is None:
        if checks is None:
            raise HTTPException(422, "请提交核对过的履历")
        rows = [
            ReviewTenure.model_validate(
                {k: v for k, v in row.items() if k in TenureInput.model_fields}
            )
            for row in checks["tenures"]
        ]
    facts = []
    affected_orgs = set()
    manually_ranked = set()
    indexed_ids: dict[int, str] = {}
    seen = set()
    for index, row in enumerate(rows):
        rank_review = row.confirm_rank_change or row.expected_rank_level is not None
        if rank_review and "rank_level" not in row.model_fields_set:
            raise HTTPException(422, "请提供核对后的职级")
        quote = row.source_quote
        if not quote or not quote.strip() or quote not in source["raw_text"]:
            raise HTTPException(422, "每段履历须引用此条资料中的原文")
        if row.title not in quote or (row.raw_org_name and row.raw_org_name not in quote):
            raise HTTPException(422, "请核对原文摘录中的机构与职务")
        if not row.confirm_date_evidence and not covers_dates(
            quote,
            row.raw_org_name,
            row.title,
            row.start_ym,
            row.end_ym,
            row.is_current,
        ):
            raise HTTPException(422, "请定位该职务对应的日期原文，或展开该段确认核对后的日期")
        resolve_organization(conn, row)
        if row.org_node_id and (row.new_org or row.remember_alias):
            affected_orgs.add(row.org_node_id)
        identity = (
            row.record_kind,
            row.org_node_id or row.raw_org_name,
            row.title,
            row.start_ym if row.start_ym is not None else quote,
        )
        if identity in seen:
            raise HTTPException(422, "同一次审核包含重复的履历段")
        seen.add(identity)
        change, existing, old_rank = tenure_change(
            conn,
            identifier,
            row,
            consider_role=row.confirm_role_change,
            expected_rank=row.expected_rank_level,
            confirm_rank=row.confirm_rank_change,
        )
        if change == "unresolved_org":
            raise HTTPException(409, "已有同名履历已绑定标准机构，请选定这段履历的机构再更新")
        if change in {"manual", "conflict", "ambiguous"}:
            raise HTTPException(409, "已有履历存在冲突，请在人物档案中核对后重新提交")
        if change == "same":
            continue
        if existing:
            update: dict[str, str | int | bool | None] = {"id": existing}
            if change == "closed":
                update.update(
                    end_ym=row.end_ym,
                    end_precision=row.end_precision or row.date_precision,
                    is_current=False,
                    source_quote=quote,
                    source_doc_id=source["id"],
                )
            if row.org_node_id:
                update["org_node_id"] = row.org_node_id
            if row.confirm_role_change:
                update["role_type"] = row.role_type
                if "explicit_principal_name" in row.model_fields_set:
                    update["explicit_principal_name"] = row.explicit_principal_name
            if rank_review and row.rank_level != old_rank:
                update["rank_level"] = row.rank_level
                manually_ranked.add(existing)
            facts.append(update)
        else:
            tenure_id = new_id()
            indexed_ids[index] = tenure_id
            facts.append(
                {
                    **row.model_dump(
                        exclude={
                            "source_doc_id",
                            "tenure_group_id",
                            "remember_alias",
                            "new_org",
                            "confirm_date_evidence",
                            "confirm_role_change",
                            "expected_rank_level",
                            "confirm_rank_change",
                        }
                    ),
                    "id": tenure_id,
                }
            )
    used = set()
    groups = []
    for group in data.groups:
        members = set(group.rows)
        if members.intersection(used) or not members.issubset(indexed_ids):
            raise HTTPException(422, "任期组只能包含本次新增且未归入其他组的履历")
        used.update(members)
        groups.append(
            GroupInput(
                tenure_ids=[indexed_ids[index] for index in sorted(members)],
                rank_override=group.rank_override,
            )
        )
    public = profile.model_dump(exclude_none=True)
    existing_profile = None
    if identifier:
        baseline = (
            data.expected_profile.model_dump(exclude_unset=True) if data.expected_profile else {}
        )
        existing_profile = official_row(conn, identifier)
        if any(existing_profile[key] != value for key, value in baseline.items()):
            raise HTTPException(409, "档案基本资料已变化，请重新核对后保存")
        public = {key: public[key] for key in baseline if key in public}
    evidence = data.profile_evidence or ProfileEvidence.model_validate(
        checks["profile_evidence"] if checks else {}
    )
    verify_portrait(conn, public, evidence, source["raw_text"])
    if "education" in public:
        education = list(existing_profile["education"]) if existing_profile else []
        for incoming in public["education"]:
            if incoming not in education:
                education.append(incoming)
        public["education"] = education
    identifier = apply_facts(
        conn,
        official_id=identifier,
        facts={
            "official": public,
            "source_doc_id": source["id"],
            "tenures": facts,
        },
    )
    conn.executemany(
        "UPDATE tenures SET is_manually_edited=1 WHERE official_id=? AND id=?",
        [(identifier, tenure_id) for tenure_id in manually_ranked],
    )
    for group in groups:
        write_group(conn, identifier, new_id(), group, update=False)
    facts_changed(conn, affected_officials(conn, affected_orgs) - {identifier})
    conn.execute(
        """
        UPDATE ingestion_tasks SET status='committed', official_id=?, commit_signature=?, display_name=?,
            updated_at=?, revision=revision+1 WHERE id=?
        """,
        (identifier, signature, profile.name, now(), task["id"]),
    )
    return identifier


def review_signature(data: Commit) -> str:
    # 已提供的 null 有清空语义，不能和省略字段合用同一个提交回执。
    return sha256(data.model_dump_json(exclude_unset=True).encode("utf-8")).hexdigest()
