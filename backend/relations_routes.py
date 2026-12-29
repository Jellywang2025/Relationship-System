"""关联列表、按证据时间过滤的邻域和逐跳最短路径。"""

import json
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from sqlite3 import Connection
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from backend.db import read_db, write_db
from backend.records_models import current_month, month_index
from backend.relations import clock_matches, recompute
from backend.relations_rules import TIERS, composite_score

router = APIRouter(prefix="/api")
MANUAL_TIERS = {"confirmed": 1, "high_suspect": 2, "to_verify": 3}


@contextmanager
def relation_snapshot(request: Request) -> Iterator[Connection]:
    with read_db(request) as conn:
        if clock_matches(conn, current_month()):
            yield conn
            return
    with write_db(request) as conn:
        recompute(conn, set())
    with read_db(request) as conn:
        yield conn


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

    def shortest(self, start: str, end: str, limit: int) -> Iterator[tuple[list[str], list[dict]]]:
        steps = self.distances(start, limit, end).get(end)
        if steps is None:
            return
        remaining = self.distances(end, steps, start)

        def collect(nodes: list[str], edges: list[dict]):
            current = nodes[-1]
            if current == end:
                yield nodes, edges
                return
            options = self.adjacent[current]
            for peer in sorted(options, key=lambda identifier: rank_edge(options[identifier])):
                if remaining.get(peer) == remaining[current] - 1:
                    yield from collect([*nodes, peer], [*edges, options[peer]])

        yield from collect([start], [])


Tier = Annotated[int, Query(ge=1, le=3)]
Depth = Annotated[int, Query(ge=1, le=2)]
Hops = Annotated[int, Query(ge=1, le=3)]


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
        result = []
        for nodes, edges in reader.shortest(from_id, to_id, max_hops):
            result.append((nodes, edges))
            if len(result) == 5:
                break
        people = profiles(conn, {identifier for nodes, _ in result for identifier in nodes})
        return {
            "paths": [
                {"nodes": [people[identifier] for identifier in nodes], "edges": edges}
                for nodes, edges in result
            ]
        }
