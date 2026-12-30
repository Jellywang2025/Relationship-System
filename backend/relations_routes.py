"""关联列表、按证据时间过滤的邻域和逐跳最短路径。"""

import json
from collections import defaultdict
from sqlite3 import Connection
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from backend.db import write_db
from backend.records_models import month_index
from backend.relations import recompute, relation_snapshot
from backend.relations_rules import TIERS, composite_score

router = APIRouter(prefix="/api")
MANUAL_TIERS = {"confirmed": 1, "high_suspect": 2, "to_verify": 3}
PathRank = tuple[int, int, float]


def dates(start: int | None, end: int | None) -> tuple[int | None, int | None]:
    if start is not None:
        month_index(start)
    if end is not None:
        month_index(end)
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "起始月份应早于或等于结束月份")
    return start, end


def profiles(conn: Connection, ids: set[str]) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT id,name,current_title,highest_rank_level,current_status FROM officials "
        "WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(ids)),),
    )
    return {row["id"]: dict(row) for row in rows}


def rank_edge(row: dict) -> tuple:
    return (
        row["manual_status"] != "confirmed",
        row["tier"],
        -row["composite_score"],
        row["official_a_id"],
        row["official_b_id"],
    )


class RelationReader:
    def __init__(
        self,
        conn: Connection,
        max_tier: int,
        interval: tuple[int | None, int | None],
    ):
        self.conn = conn
        self.max_tier = max_tier
        self.start, self.end = interval
        self.filtered = self.start is not None or self.end is not None
        self.loaded: set[str] = set()
        self.adjacent: dict[str, dict[str, dict]] = defaultdict(dict)

    def visible(self, row: dict) -> bool:
        if not self.filtered:
            return True
        first, last = row["start_ym"], row["end_ym"]
        return (
            first is not None
            and last is not None
            and (
                (self.start is None or last >= self.start)
                and (self.end is None or first <= self.end)
            )
        )

    def incident(self, table: str, ids: str):
        return self.conn.execute(
            f"SELECT * FROM {table} WHERE official_a_id IN (SELECT value FROM json_each(?)) "
            f"UNION ALL SELECT * FROM {table} WHERE official_b_id IN (SELECT value FROM json_each(?)) "
            "AND official_a_id NOT IN (SELECT value FROM json_each(?))",
            (ids, ids, ids),
        )

    def load(self, identifiers: set[str]) -> None:
        missing = identifiers - self.loaded
        if not missing:
            return
        self.loaded.update(missing)
        ids = json.dumps(sorted(missing))
        persisted: dict[tuple[str, str], dict] = {}
        overrides: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for row in self.incident("manual_relations", ids):
            overrides[row["official_a_id"], row["official_b_id"]].append(dict(row))
        for row in self.incident("relation_edges", ids):
            key = (row["official_a_id"], row["official_b_id"])
            if row["tier"] <= self.max_tier or any(
                MANUAL_TIERS.get(manual["status"], 4) <= self.max_tier
                for manual in overrides.get(key, ())
            ):
                persisted[key] = dict(row)
        self.merge(persisted, overrides)

    def merge(
        self, persisted: dict[tuple[str, str], dict], overrides: dict[tuple[str, str], list[dict]]
    ):
        for pair in persisted.keys() | overrides.keys():
            manual = overrides.get(pair, [])
            if any(row["status"] == "excluded" for row in manual):
                continue
            best = min(manual, key=lambda m: (MANUAL_TIERS[m["status"]], m["id"]), default=None)
            derived = persisted.get(pair)
            evidence = (
                [row for row in json.loads(derived["evidence_json"]) if self.visible(row)]
                if derived
                else []
            )
            if not evidence and (self.filtered or not best):
                continue
            rules = list(dict.fromkeys(row["rule"] for row in evidence))
            manual_status = best["status"] if best else None
            tier = min(
                (TIERS[rule] for rule in rules), default=MANUAL_TIERS[best["status"]] if best else 3
            )
            if tier > self.max_tier and (not best or MANUAL_TIERS[best["status"]] > self.max_tier):
                continue
            score = 0
            if evidence and derived:
                score = derived["composite_score"]
                if self.filtered:
                    scores = {}
                    for item in evidence:
                        rule = item["rule"]
                        scores[rule] = max(scores.get(rule, 0), item["rule_score"])
                    score = composite_score(scores)
            a, b = pair
            result = {
                "official_a_id": a,
                "official_b_id": b,
                "tier": tier,
                "composite_score": score,
                "matched_rules": rules,
                "evidence": evidence,
                "manual_status": manual_status,
                "manual_relations": sorted(
                    manual, key=lambda m: (MANUAL_TIERS[m["status"]], m["id"])
                ),
                "direction": best["direction"] if best else "undirected",
            }
            self.adjacent[a][b] = self.adjacent[b][a] = result

    def read_pairs(self, pairs: set[tuple[str, str]]) -> None:
        ids = json.dumps([sorted(pair) for pair in pairs])
        persisted = {}
        overrides = defaultdict(list)
        for table in ("relation_edges", "manual_relations"):
            for row in self.conn.execute(
                f"""
                SELECT e.* FROM json_each(?) AS requested
                JOIN {table} e ON e.official_a_id=json_extract(requested.value,'$[0]')
                    AND e.official_b_id=json_extract(requested.value,'$[1]')
                """,
                (ids,),
            ):
                pair = row["official_a_id"], row["official_b_id"]
                if table == "relation_edges":
                    persisted[pair] = dict(row)
                else:
                    overrides[pair].append(dict(row))
        self.merge(persisted, overrides)

    def distances(self, start: str, depth: int, target: str | None = None) -> dict[str, int]:
        frontier = {start}
        distance = {start: 0}
        for level in range(1, depth + 1):
            self.load(frontier)
            frontier = {
                peer for owner in frontier for peer in self.adjacent[owner]
            } - distance.keys()
            distance.update(dict.fromkeys(frontier, level))
            if not frontier or target in frontier:
                break
        return distance

    def eligible_pairs(
        self,
        a_ids: set[str],
        *,
        bridge: tuple[dict[str, PathRank], dict[str, PathRank]] | None = None,
    ):
        """路径搜索只投影端点。完整证据只在已经选定的路径上读取。"""
        if not a_ids:
            return []
        other = "" if bridge is None else "AND {other} IN (SELECT key FROM json_each(:last))"
        query = " UNION ".join(
            f"""
            SELECT {anchor} AS a, {peer} AS b FROM {table}
            WHERE {anchor} IN (SELECT value FROM json_each(:anchors))
            {other.format(other=peer)}
            """
            for table in ("relation_edges", "manual_relations")
            for anchor, peer in (
                ("official_a_id", "official_b_id"),
                ("official_b_id", "official_a_id"),
            )
        )
        time_filter = ""
        if self.filtered:
            time_filter = """
                AND EXISTS (
                    SELECT 1 FROM json_each(e.evidence_json) proof
                    WHERE proof.value ->> '$.start_ym' <= coalesce(:latest, 999912)
                      AND proof.value ->> '$.end_ym' >= coalesce(:earliest, 100001)
                      AND (manual.confirmed OR proof.value ->> '$.rule'
                           IN (SELECT value FROM json_each(:rules)))
                )
            """
        scores_join = ""
        ordering = "ORDER BY p.a,p.b"
        if bridge is not None:
            scores_join = """
                JOIN json_each(:first) AS initial_edge ON initial_edge.key=p.a
                JOIN json_each(:last) AS final_edge ON final_edge.key=p.b
            """
            ordering = """
                ORDER BY (coalesce(manual.priority,0)
                    + (initial_edge.value ->> '$[0]') + (final_edge.value ->> '$[0]')) DESC,
                    (coalesce(e.tier,manual.layer,3)
                    + (initial_edge.value ->> '$[1]') + (final_edge.value ->> '$[1]')),
                    (coalesce(e.composite_score,0)
                    + (initial_edge.value ->> '$[2]') + (final_edge.value ->> '$[2]')) DESC,
                    p.a,p.b LIMIT 5
            """
        first, last = bridge or ({}, {})
        return self.conn.execute(
            f"""
            WITH pairs(a,b) AS ({query})
            SELECT p.a,p.b,coalesce(manual.priority,0) AS priority,
                coalesce(e.tier,manual.layer,3) AS layer,coalesce(e.composite_score,0) AS strength
            FROM pairs p
            LEFT JOIN relation_edges e ON e.official_a_id=min(p.a,p.b) AND e.official_b_id=max(p.a,p.b)
            LEFT JOIN (
                SELECT official_a_id,official_b_id,max(status IN (
                    SELECT value FROM json_each(:states)
                )) AS confirmed,max(status='excluded') AS excluded,
                    max(status='confirmed') AS priority,
                    min(CASE status WHEN 'confirmed' THEN 1 WHEN 'high_suspect' THEN 2 ELSE 3 END) AS layer
                FROM manual_relations GROUP BY official_a_id,official_b_id
            ) manual ON manual.official_a_id=min(p.a,p.b) AND manual.official_b_id=max(p.a,p.b)
            {scores_join}
            WHERE (e.tier<=:tier OR manual.confirmed) AND NOT coalesce(manual.excluded,0)
            {time_filter}
            {ordering}
            """,
            {
                "anchors": json.dumps(sorted(a_ids)),
                "first": json.dumps(first),
                "last": json.dumps(last),
                "tier": self.max_tier,
                "states": json.dumps(
                    [status for status, tier in MANUAL_TIERS.items() if tier <= self.max_tier]
                ),
                "rules": json.dumps(
                    [rule for rule, tier in TIERS.items() if tier <= self.max_tier]
                ),
                "earliest": self.start,
                "latest": self.end,
            },
        ).fetchall()

    def shortest(self, start: str, end: str, limit: int) -> list[list[str]]:
        first = {
            row["b"]: (row["priority"], row["layer"], row["strength"])
            for row in self.eligible_pairs({start})
        }
        if end in first:
            return [[start, end]]
        if not first or limit == 1:
            return []
        last = {
            row["b"]: (row["priority"], row["layer"], row["strength"])
            for row in self.eligible_pairs({end})
        }
        if not last:
            return []
        if shared := first.keys() & last.keys():

            def middle_rank(middle: str):
                first_edge, final_edge = first[middle], last[middle]
                return (
                    -first_edge[0] - final_edge[0],
                    first_edge[1] + final_edge[1],
                    -first_edge[2] - final_edge[2],
                    middle,
                )

            return [[start, middle, end] for middle in sorted(shared, key=middle_rank)[:5]]
        if limit == 2:
            return []
        return [
            [start, row["a"], row["b"], end]
            for row in self.eligible_pairs(set(first), bridge=(first, last))
        ]


Tier = Annotated[int, Query(ge=1, le=3)]
Depth = Annotated[int, Query(ge=1, le=2)]
Hops = Annotated[int, Query(ge=1, le=3)]


@router.post("/relations/recompute", status_code=204)
def recompute_relations(request: Request):
    with write_db(request) as conn:
        recompute(conn, set(), force=True)


@router.get("/relations/summary")
def relation_summary(request: Request, limit: Annotated[int, Query(ge=1, le=20)] = 4):
    with relation_snapshot(request) as conn:
        eligible = """
            FROM relation_edges e
            WHERE e.tier = 1 AND NOT EXISTS (
                SELECT 1 FROM manual_relations m
                WHERE m.official_a_id = e.official_a_id AND m.official_b_id = e.official_b_id
                    AND m.status = 'excluded'
            )
        """
        counts = conn.execute(
            """
            SELECT count(*) AS total, coalesce(sum(EXISTS (
                SELECT 1 FROM manual_relations m
                WHERE m.official_a_id = e.official_a_id AND m.official_b_id = e.official_b_id
                    AND m.status = 'confirmed'
            )), 0) AS confirmed
            """
            + eligible
        ).fetchone()
        pairs = [
            tuple(row)
            for row in conn.execute(
                "SELECT e.official_a_id, e.official_b_id "
                + eligible
                + " ORDER BY e.composite_score DESC, e.official_a_id, e.official_b_id LIMIT ?",
                (limit,),
            )
        ]
        reader = RelationReader(conn, 1, (None, None))
        reader.read_pairs(set(pairs))
        people = profiles(conn, {identifier for pair in pairs for identifier in pair})
        return {
            **dict(counts),
            "edges": [reader.adjacent[a][b] for a, b in pairs],
            "nodes": list(people.values()),
        }


@router.get("/officials/{identifier}/relations")
def list_relations(request: Request, identifier: str, max_tier: Tier = 3):
    with relation_snapshot(request) as conn:
        if not profiles(conn, {identifier}):
            raise HTTPException(404, "人物档案不存在")
        reader = RelationReader(conn, max_tier, (None, None))
        reader.load({identifier})
        return {"items": sorted(reader.adjacent[identifier].values(), key=rank_edge)}


@router.get("/graph")
def graph(
    request: Request,
    focus_id: str,
    depth: Depth = 1,
    max_tier: Tier = 3,
    start_ym: int | None = None,
    end_ym: int | None = None,
):
    interval = dates(start_ym, end_ym)
    with relation_snapshot(request) as conn:
        if not profiles(conn, {focus_id}):
            raise HTTPException(404, "人物档案不存在")
        reader = RelationReader(conn, max_tier, interval)
        visible = reader.distances(focus_id, depth)
        reader.load(set(visible))
        edges = [
            edge
            for node in visible
            for peer, edge in reader.adjacent[node].items()
            if node < peer and peer in visible
        ]
        all_nodes = profiles(conn, set(visible))
        return {
            "nodes": [
                all_nodes[node] for node in sorted(visible, key=lambda node: (visible[node], node))
            ],
            "edges": sorted(edges, key=rank_edge),
        }


@router.get("/paths")
def paths(
    request: Request,
    from_id: str,
    to_id: str,
    max_hops: Hops = 3,
    max_tier: Tier = 1,
    start_ym: int | None = None,
    end_ym: int | None = None,
):
    interval = dates(start_ym, end_ym)
    if from_id == to_id:
        raise HTTPException(422, "请选择两位不同的人物")
    with relation_snapshot(request) as conn:
        if len(profiles(conn, {from_id, to_id})) != 2:
            raise HTTPException(404, "人物档案不存在")
        reader = RelationReader(conn, max_tier, interval)
        result = reader.shortest(from_id, to_id, max_hops)
        reader.read_pairs({(a, b) for nodes in result for a, b in zip(nodes, nodes[1:])})
        people = profiles(conn, {identifier for nodes in result for identifier in nodes})
        return {
            "paths": [
                {
                    "nodes": [people[identifier] for identifier in nodes],
                    "edges": [reader.adjacent[a][b] for a, b in zip(nodes, nodes[1:])],
                }
                for nodes in result
            ]
        }
