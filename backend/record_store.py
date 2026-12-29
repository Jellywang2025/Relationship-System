import json
import sqlite3
from collections.abc import Sequence

from fastapi import HTTPException

from backend.records_models import SHORT_NAME_FIELDS, normalize_short_name, normalize_short_names


def one(
    conn: sqlite3.Connection,
    sql: str,
    parameters: Sequence,
    message: str = "记录不存在",
) -> dict:
    row = conn.execute(sql, parameters).fetchone()
    if row is None:
        raise HTTPException(404, message)
    return dict(row)


def save(
    conn: sqlite3.Connection,
    table: str,
    identifier: str,
    values: dict,
    *,
    update: bool,
    key: str = "id",
) -> None:
    # 表名和字段均来自模块常量或已校验的数据模型，业务值全部使用绑定参数。
    if update:
        setters = ", ".join(f"{field}=?" for field in values)
        conn.execute(f"UPDATE {table} SET {setters} WHERE {key}=?", (*values.values(), identifier))
    else:
        columns = ", ".join((key, *values))
        parameters = ", ".join("?" for _ in range(len(values) + 1))
        conn.execute(
            f"INSERT INTO {table} ({columns}) VALUES ({parameters})",
            (identifier, *values.values()),
        )


def delete(conn: sqlite3.Connection, table: str, identifier: str) -> None:
    try:
        conn.execute(f"DELETE FROM {table} WHERE id=?", (identifier,))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "该记录仍被引用，请先调整关联") from None


def wire(row: sqlite3.Row | dict) -> dict:
    data = {
        key.removesuffix("_json"): json.loads(value) if key.endswith("_json") else value
        for key, value in dict(row).items()
    }
    for field in SHORT_NAME_FIELDS.intersection(data):
        data[field] = normalize_short_names(data[field])
    return data


def register_short_name(conn: sqlite3.Connection) -> None:
    conn.create_function("short_name", 1, normalize_short_name, deterministic=True)


def check_edit(current: dict, changes: dict, expected: object, editable: set[str]) -> None:
    if expected is None:
        return
    if (
        not isinstance(expected, dict)
        or expected.keys() != changes.keys()
        or not expected.keys() <= editable
    ):
        raise HTTPException(422, "请同时提交改动字段的编辑前原值")
    for key, value in expected.items():
        if (
            key == "aliases"
            and isinstance(value, list)
            and all(isinstance(item, str) for item in value)
        ):
            value = normalize_short_names(value)
        if json.dumps(value, sort_keys=True) != json.dumps(current[key], sort_keys=True):
            raise HTTPException(409, "编辑的字段已被修改，请重新读取后保存")


def encode(values: dict, *fields: str) -> dict:
    encoded = values.copy()
    for field in fields:
        encoded[f"{field}_json"] = json.dumps(encoded.pop(field), ensure_ascii=False)
    return encoded


# 同时遍历直接下辖和行政区划归属。UNION 去重也保护已有分支异常的数据。
SCOPE = """
WITH RECURSIVE scope(id) AS (
    SELECT id FROM org_nodes WHERE id IN (SELECT value FROM json_each(:scope_ids))
    UNION
    SELECT org.id FROM org_nodes org JOIN scope
        ON org.parent_id=scope.id OR org.region_id=scope.id
)
"""


def affected_officials(conn: sqlite3.Connection, seeds: set[str]) -> set[str]:
    if not seeds:
        return set()
    rows = conn.execute(
        SCOPE
        + """
        , schools(name) AS (
            SELECT name FROM org_nodes
            WHERE id IN (SELECT id FROM scope) AND (node_type='school' OR org_category='training')
            UNION SELECT alias_name FROM org_aliases JOIN org_nodes ON org_node_id=org_nodes.id
            WHERE org_node_id IN (SELECT id FROM scope)
              AND (node_type='school' OR org_category='training')
        )
        SELECT official_id FROM tenures WHERE org_node_id IN (SELECT id FROM scope)
        UNION SELECT id FROM officials WHERE hometown_region_id IN (SELECT id FROM scope)
        UNION SELECT official_id FROM tenure_groups WHERE primary_region_id IN (SELECT id FROM scope)
        UNION SELECT official_id FROM tenures
            WHERE record_kind='education' AND raw_org_name IN (SELECT name FROM schools)
        UNION SELECT id FROM officials WHERE EXISTS (
            SELECT 1 FROM json_each(education_json) WHERE json_extract(value,'$.school') IN schools
        )
        """,
        {"scope_ids": json.dumps(sorted(seeds))},
    )
    return {row[0] for row in rows}
