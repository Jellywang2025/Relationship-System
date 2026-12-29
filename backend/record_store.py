import json
import sqlite3
from collections.abc import Sequence

from fastapi import HTTPException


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
    return {
        key.removesuffix("_json"): json.loads(value) if key.endswith("_json") else value
        for key, value in dict(row).items()
    }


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
        SELECT official_id FROM tenures WHERE org_node_id IN (SELECT id FROM scope)
        UNION SELECT id FROM officials WHERE hometown_region_id IN (SELECT id FROM scope)
        UNION SELECT official_id FROM tenure_groups WHERE primary_region_id IN (SELECT id FROM scope)
        """,
        {"scope_ids": json.dumps(sorted(seeds))},
    )
    return {row[0] for row in rows}
