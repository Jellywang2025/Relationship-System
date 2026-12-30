import json
import sqlite3

from fastapi import APIRouter, HTTPException, Request, Response

from backend.db import read_db, write_db
from backend.record_store import (
    SCOPE,
    affected_officials,
    check_edit,
    delete,
    one,
    register_short_name,
    save,
)
from backend.records import facts_changed, region_ref
from backend.records_models import (
    NAME_LIST_LIMIT,
    MergeInput,
    OrgInput,
    new_id,
    normalize_short_names,
    parse,
)

router = APIRouter(prefix="/api/orgs")
REGION_LEVELS = ("country", "province", "city", "county")


def org_row(conn: sqlite3.Connection, identifier: str) -> dict:
    row = one(conn, "SELECT * FROM org_nodes WHERE id=?", (identifier,), "机构不存在")
    row["aliases"] = sorted(
        normalize_short_names(
            [
                alias[0]
                for alias in conn.execute(
                    "SELECT alias_name FROM org_aliases WHERE org_node_id=? ORDER BY alias_name",
                    (identifier,),
                )
            ]
        )
    )
    return row


def lineage_seeds(conn: sqlite3.Connection, *group_ids: str | None) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            "SELECT id FROM org_nodes WHERE lineage_group_id IN (SELECT value FROM json_each(?))",
            (json.dumps([key for key in group_ids if key is not None]),),
        )
    }


def ensure_outside_scope(conn: sqlite3.Connection, source: str, target: str) -> None:
    if (
        source == target
        or conn.execute(
            SCOPE + "SELECT 1 FROM scope WHERE id=:target",
            {"scope_ids": json.dumps([source]), "target": target},
        ).fetchone()
    ):
        raise HTTPException(409, "机构不能归入自身或下辖节点")


def add_alias(conn: sqlite3.Connection, identifier: str, alias: str) -> None:
    if conn.execute(
        "SELECT 1 FROM org_aliases WHERE short_name(alias_name)=? AND org_node_id<>?",
        (alias, identifier),
    ).fetchone():
        raise HTTPException(409, "该别名已归属其他机构")
    if conn.execute("SELECT 1 FROM org_aliases WHERE alias_name=?", (alias,)).fetchone():
        return
    save(
        conn,
        "org_aliases",
        new_id(),
        {"org_node_id": identifier, "alias_name": alias, "created_by": "user_confirmed"},
        update=False,
    )


def write_aliases(conn: sqlite3.Connection, identifier: str, aliases: list[str]) -> None:
    register_short_name(conn)
    conn.execute(
        "DELETE FROM org_aliases WHERE org_node_id=? AND alias_name NOT IN (SELECT value FROM json_each(?))",
        (identifier, json.dumps(aliases)),
    )
    for alias in aliases:
        add_alias(conn, identifier, alias)


def write_org(
    conn: sqlite3.Connection,
    identifier: str,
    data: OrgInput,
    *,
    update: bool,
    replace_aliases: bool = True,
):
    if data.parent_id:
        parent = org_row(conn, data.parent_id)
        ensure_outside_scope(conn, identifier, data.parent_id)
        if data.region_level and (
            not parent["region_level"]
            or REGION_LEVELS.index(data.region_level) <= REGION_LEVELS.index(parent["region_level"])
        ):
            raise HTTPException(409, "区划上级须采用更高的区划层级")
    if data.region_id:
        region_ref(conn, data.region_id)
        ensure_outside_scope(conn, identifier, data.region_id)
    if update:
        if conn.execute(
            "SELECT 1 FROM org_nodes WHERE parent_id=? AND region_level IS NOT NULL AND "
            "CASE region_level WHEN 'country' THEN 1 WHEN 'province' THEN 2 "
            "WHEN 'city' THEN 3 ELSE 4 END <= ?",
            (identifier, (REGION_LEVELS.index(data.region_level) + 1 if data.region_level else 4)),
        ).fetchone():
            raise HTTPException(409, "请先调整下辖区划的层级")
        if (
            data.node_type != "region"
            and conn.execute(
                """
            SELECT 1 FROM org_nodes WHERE region_id=?
            UNION ALL SELECT 1 FROM officials WHERE hometown_region_id=?
            UNION ALL SELECT 1 FROM tenure_groups WHERE primary_region_id=?
            """,
                (identifier, identifier, identifier),
            ).fetchone()
        ):
            raise HTTPException(409, "该节点仍有行政区划引用")
    save(conn, "org_nodes", identifier, data.model_dump(exclude={"aliases"}), update=update)
    if replace_aliases:
        write_aliases(conn, identifier, data.aliases)


@router.get("")
def list_orgs(request: Request):
    with read_db(request) as conn:
        by_org: dict[str, list[str]] = {}
        for alias, identifier in conn.execute(
            "SELECT alias_name, org_node_id FROM org_aliases ORDER BY alias_name"
        ):
            by_org.setdefault(identifier, []).append(alias)
        return {
            "items": [
                {**dict(row), "aliases": sorted(normalize_short_names(by_org.get(row["id"], [])))}
                for row in conn.execute("SELECT * FROM org_nodes ORDER BY name, id")
            ]
        }


@router.get("/{identifier}")
def get_org(request: Request, identifier: str):
    with read_db(request) as conn:
        return org_row(conn, identifier)


@router.post("", status_code=201)
def create_org(request: Request, data: OrgInput, skip_recompute: bool = False):
    with write_db(request) as conn:
        identifier = new_id()
        write_org(conn, identifier, data, update=False)
        if not skip_recompute:
            seeds = lineage_seeds(conn, data.lineage_group_id) | {identifier}
            facts_changed(conn, affected_officials(conn, seeds))
        return org_row(conn, identifier)


@router.patch("/{identifier}")
def change_org(request: Request, identifier: str, changes: dict, skip_recompute: bool = False):
    with write_db(request) as conn:
        old = org_row(conn, identifier)
        expected = changes.pop("expected", None)
        check_edit(old, changes, expected, set(OrgInput.model_fields))
        if not changes:
            return old
        data = parse(OrgInput, {**{k: v for k, v in old.items() if k != "id"}, **changes})
        seeds = lineage_seeds(conn, old["lineage_group_id"], data.lineage_group_id) | {identifier}
        refresh = not skip_recompute or bool(changes.keys() & {"node_type", "region_id"})
        affected = affected_officials(conn, seeds) if refresh else None
        write_org(conn, identifier, data, update=True, replace_aliases="aliases" in changes)
        if affected is not None:
            facts_changed(
                conn, affected | affected_officials(conn, seeds), skip_recompute=skip_recompute
            )
        return org_row(conn, identifier)


@router.delete("/{identifier}", status_code=204)
def remove_org(request: Request, identifier: str):
    with write_db(request) as conn:
        org = org_row(conn, identifier)
        seeds = lineage_seeds(conn, org["lineage_group_id"])
        affected = affected_officials(conn, seeds | {identifier})
        delete(conn, "org_nodes", identifier)
        facts_changed(conn, affected | affected_officials(conn, seeds))
    return Response(status_code=204)


@router.post("/{identifier}/merge")
def merge_org(request: Request, identifier: str, data: MergeInput):
    with write_db(request) as conn:
        source = org_row(conn, identifier)
        target = org_row(conn, data.target_id)
        keep = data.target_id
        ensure_outside_scope(conn, identifier, keep)
        if source["region_level"] != target["region_level"]:
            raise HTTPException(409, "请合并同层级的重复区划或机构")
        source_group, target_group = source["lineage_group_id"], target["lineage_group_id"]
        if source_group and target_group and source_group != target_group:
            raise HTTPException(409, "请先核对两个节点的历史沿革组")
        aliases = [*source["aliases"], *target["aliases"]]
        if source["name"] != target["name"]:
            aliases.append(source["name"])
        aliases = normalize_short_names(aliases)
        if len(aliases) > NAME_LIST_LIMIT:
            raise HTTPException(409, "合并后的别名超过上限，请先整理别名")
        seeds = lineage_seeds(conn, source_group, target_group) | {identifier, keep}
        affected = affected_officials(conn, seeds)
        for table, column in (
            ("org_nodes", "parent_id"),
            ("org_nodes", "region_id"),
            ("tenures", "org_node_id"),
            ("officials", "hometown_region_id"),
            ("tenure_groups", "primary_region_id"),
            ("org_aliases", "org_node_id"),
        ):
            conn.execute(f"UPDATE {table} SET {column}=? WHERE {column}=?", (keep, identifier))
        write_aliases(conn, keep, aliases)
        if source_group and not target_group:
            conn.execute("UPDATE org_nodes SET lineage_group_id=? WHERE id=?", (source_group, keep))
        delete(conn, "org_nodes", identifier)
        facts_changed(conn, affected | affected_officials(conn, seeds))
        return org_row(conn, keep)
