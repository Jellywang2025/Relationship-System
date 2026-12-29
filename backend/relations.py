"""在事实事务内更新受影响的推演边，人工关系由读取层独立合成。"""

import json
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from sqlite3 import Connection

from fastapi import Request

from backend.db import read_db, write_db
from backend.record_store import wire
from backend.records_models import current_month, month_index
from backend.relations_rules import POLICY, Job, Org, Person, evaluate, explicit
from backend.relations_tenure import Period, refresh_groups, window

# 推演算法行为变更时递增，避免同月升级继续使用旧边。
RULES_VERSION = 1
POLICY_DIGEST = sha256(f"{RULES_VERSION}\n{POLICY}".encode("utf-8")).hexdigest()


class Organizations:
    def __init__(self, conn: Connection):
        self.rows = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM org_nodes")}
        self.nodes = {
            identifier: Org(
                ("lineage", row["lineage_group_id"])
                if row["lineage_group_id"]
                else ("id", identifier),
                row["name"],
                row["node_type"],
                row["org_category"],
                row["admin_level"],
                row["region_level"],
            )
            for identifier, row in self.rows.items()
        }
        self.aliases = {
            row["alias_name"]: row["org_node_id"]
            for row in conn.execute("SELECT alias_name, org_node_id FROM org_aliases")
        }
        self.school_names = defaultdict(set)
        for identifier, node in self.nodes.items():
            self.school_names[node.name].add(identifier)
        self.locations = {identifier: self.location(identifier) for identifier in self.nodes}

    def city(self, region_id: str | None) -> Org | None:
        visited = set()
        while region_id in self.rows and region_id not in visited:
            visited.add(region_id)
            node = self.nodes[region_id]
            if node.region_level == "city":
                return node
            region_id = self.rows[region_id]["parent_id"]
        return None

    def location(self, identifier: str) -> tuple[Org | None, Org | None, Org | None]:
        origin = self.nodes[identifier]
        region_id = identifier if origin.kind == "region" else self.rows[identifier]["region_id"]
        current = self.rows[identifier]["parent_id"]
        system = None
        visited = {identifier}
        while current in self.rows and current not in visited:
            row = self.rows[current]
            node = self.nodes[current]
            if node.kind == "region":
                region_id = region_id or current
                break
            region_id = region_id or row["region_id"]
            system = node
            visited.add(current)
            current = row["parent_id"]
        # 无上下级机构节点时，机构本身仍可作为跨机构调入的目的地。
        if origin.kind != "region":
            system = system or origin
        region = self.nodes.get(region_id) if region_id else None
        return region, self.city(region_id), system

    def school(self, name: str) -> Org:
        ids = self.school_names.get(name, set())
        identifier = next(iter(ids)) if len(ids) == 1 else None
        if not ids:
            identifier = self.aliases.get(name)
        node = self.nodes.get(identifier) if identifier else None
        if node and (node.kind == "school" or node.category == "training"):
            return node
        # 重名标准院校无法消歧时，各未归一记录不参与匹配。
        if ids:
            return Org(("ambiguous_school", name), name, "school", "other", 0, None)
        return Org(("school", name), name, "school", "other", 0, None)


def load_people(conn: Connection, evaluation_month: int) -> dict[str, Person]:
    geography = Organizations(conn)
    jobs: dict[str, list[Job]] = defaultdict(list)
    for row in conn.execute(
        """
        SELECT t.id,t.official_id,t.tenure_group_id,t.record_kind,t.start_ym,t.end_ym,
               t.is_current,t.org_node_id,t.raw_org_name,t.title,t.role_type,t.is_concurrent,
               t.start_precision,t.end_precision,t.explicit_principal_name,t.source_quote,
               t.source_doc_id,s.source_url,coalesce(g.max_rank_level,t.rank_level) AS rank
        FROM tenures t
        LEFT JOIN tenure_groups g ON g.id=t.tenure_group_id
        LEFT JOIN source_documents s ON s.id=t.source_doc_id ORDER BY t.id
        """
    ):
        row = dict(row)
        org_id = row["org_node_id"]
        region, city, system = geography.locations.get(org_id, (None, None, None))
        org = geography.nodes.get(org_id)
        if not org and row["record_kind"] == "education" and row["raw_org_name"]:
            org = geography.school(row["raw_org_name"])
        jobs[row["official_id"]].append(
            Job(
                id=row["id"],
                group_id=row["tenure_group_id"],
                kind=row["record_kind"],
                period=window(row, evaluation_month),
                org=org,
                region=region,
                city=city,
                system=system,
                title=row["title"],
                rank=row["rank"],
                role=row["role_type"],
                start_precision=row["start_precision"],
                end_precision=row["end_precision"],
                concurrent=bool(row["is_concurrent"]),
                principal=row["explicit_principal_name"],
                quote=row["source_quote"],
                source_id=row["source_doc_id"],
                source_url=row["source_url"],
                start=month_index(row["start_ym"]) if row["start_ym"] else None,
                current=bool(row["is_current"]),
            )
        )
    people = {}
    for item in conn.execute(
        "SELECT id,name,aliases_json,education_json,hometown_region_id FROM officials"
    ):
        row = wire(item)
        identifier = row["id"]
        home = geography.nodes.get(row["hometown_region_id"])
        for entry in row["education"]:
            school = geography.school(entry["school"])
            first, last = entry["start_year"], entry["end_year"]
            period = Period(first * 12, last * 12 + 11) if first and last else None
            jobs[identifier].append(
                Job(
                    id=None,
                    group_id=None,
                    kind="education",
                    period=period,
                    org=school,
                    region=None,
                    city=None,
                    system=None,
                    title=None,
                    rank=None,
                    role="student",
                    start_precision="year" if first else "unknown",
                    end_precision="year" if last else "unknown",
                )
            )
        people[identifier] = Person(
            identifier,
            tuple(dict.fromkeys((row["name"], *row["aliases"]))),
            tuple(jobs[identifier]),
            home,
            geography.city(row["hometown_region_id"]),
        )
    return people


class Candidates:
    def __init__(self, people: dict[str, Person]):
        self.keys: dict[str, set[tuple]] = defaultdict(set)
        self.owners: dict[tuple, set[str]] = defaultdict(set)
        self.name_owners: dict[str, set[str]] = defaultdict(set)
        for person in people.values():
            for name in person.names:
                self.name_owners[name].add(person.id)
            for home in (person.home, person.home_city):
                if home and home.region_level in {"city", "county"}:
                    self.keys[person.id].add(("home", *home.key))
            for job in person.jobs:
                if job.org and job.org.key[0] != "ambiguous_school":
                    self.keys[person.id].add((job.kind == "employment", *job.org.key))
                if job.kind == "employment":
                    for region in (job.region, job.city):
                        if region:
                            self.keys[person.id].add(("region", *region.key))
        for person in people.values():
            for job in person.jobs:
                if job.kind != "employment":
                    continue
                if job.principal:
                    names = [job.principal]
                elif any(
                    word in (job.title or "") or word in (job.quote or "")
                    for word in ("秘书", "助理")
                ):
                    text = (job.title or "") + (job.quote or "")
                    names = [name for name in self.name_owners if name in text]
                else:
                    continue
                for name in names:
                    for identifier in self.name_owners.get(name, ()):
                        if explicit(job, person, people[identifier], self.name_owners):
                            self.keys[person.id].add(("principal", person.id, identifier))
                            self.keys[identifier].add(("principal", person.id, identifier))
        for identifier, keys in self.keys.items():
            for key in keys:
                self.owners[key].add(identifier)

    def peers(self, identifier: str) -> set[str]:
        return set().union(*(self.owners[key] for key in self.keys[identifier])) - {identifier}


def clock_matches(conn: Connection, month: int) -> bool:
    row = conn.execute("SELECT evaluation_month,policy_digest FROM relation_clock").fetchone()
    return row is not None and tuple(row) == (month, POLICY_DIGEST)


@contextmanager
def relation_snapshot(request: Request) -> Iterator[Connection]:
    """在读取任何派生任期或关系之前，应用常驻实例的跨月更新。"""
    with read_db(request) as conn:
        if clock_matches(conn, current_month()):
            yield conn
            return
    with write_db(request) as conn:
        recompute(conn, set())
    with read_db(request) as conn:
        yield conn


def recompute(conn: Connection, official_ids: set[str], *, force: bool = False) -> None:
    month = current_month()
    all_rows = force or not clock_matches(conn, month)
    if not (all_rows or official_ids):
        return
    if all_rows:
        official_ids = {row[0] for row in conn.execute("SELECT id FROM officials")}
    refresh_groups(conn, official_ids, month)
    people = load_people(conn, month)
    candidates = Candidates(people)
    if all_rows:
        conn.execute("DELETE FROM relation_edges")
    else:
        ids = json.dumps(sorted(official_ids))
        for endpoint in ("official_a_id", "official_b_id"):
            conn.execute(
                f"DELETE FROM relation_edges WHERE {endpoint} IN (SELECT value FROM json_each(?))",
                (ids,),
            )

    def edges():
        for identifier in sorted(official_ids & people.keys()):
            for peer in sorted(candidates.peers(identifier)):
                if peer < identifier and peer in official_ids:
                    continue
                a, b = sorted((identifier, peer))
                match = evaluate(people[a], people[b], candidates.name_owners)
                if match:
                    tier, score, evidence = match
                    yield (
                        a,
                        b,
                        tier,
                        score,
                        json.dumps(evidence, ensure_ascii=False, separators=(",", ":")),
                    )

    conn.executemany("INSERT INTO relation_edges VALUES (?,?,?,?,?)", edges())
    conn.execute(
        "INSERT INTO relation_clock VALUES (1,?,?) ON CONFLICT(id) DO UPDATE "
        "SET evaluation_month=excluded.evaluation_month,policy_digest=excluded.policy_digest",
        (month, POLICY_DIGEST),
    )
