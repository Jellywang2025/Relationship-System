"""AC-10 合成夹具与常驻 HTTP 基准，独立 Compose 实例通过统一检查入口调用。"""

import json
import math
import random
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid5

SEED = 41007
PEOPLE = 1000
ORG_COUNT = 100
OFFICES_PER_CITY = 5
TENURES_PER_PERSON = 10
WARMUPS = 5
MEASUREMENTS = 100
BRIDGES = [(offset, offset + 50) for offset in range(0, 50, 5)]
PRINCIPALS = dict(BRIDGES)


def identifier(kind: str, index: int) -> str:
    return str(uuid5(NAMESPACE_URL, f"relationship-synthetic-{SEED}-{kind}-{index}"))


def seed_database() -> None:
    # 此段通过容器内同一 Python 解释器执行，复用实际迁移和事实写入入口。
    from backend.config import Config
    from backend.db import Database
    from backend.record_orgs import write_org
    from backend.records import facts_changed, write_profile, write_tenure
    from backend.records_models import OrgInput

    database = Database(Config.from_env())
    randomizer = random.Random(SEED)
    officials = set()
    with database.write() as conn:
        for city in range(ORG_COUNT // OFFICES_PER_CITY):
            write_org(
                conn,
                identifier("city", city),
                OrgInput(name=f"合成区划{city:02}", node_type="region", region_level="city"),
                update=False,
            )
        for org in range(ORG_COUNT):
            city_id = identifier("city", org // OFFICES_PER_CITY)
            write_org(
                conn,
                identifier("org", org),
                OrgInput(
                    name=f"合成机构{org:03}",
                    node_type="org",
                    region_id=city_id,
                    parent_id=city_id,
                    aliases=[f"演练单位{org:03}"],
                ),
                update=False,
            )
        for index in range(PEOPLE):
            person = identifier("official", index)
            officials.add(person)
            write_profile(
                conn, person, {"name": f"合成档案{index:04}", "aliases": [f"别称{index:04}"]}
            )
            for employment in range(TENURES_PER_PERSON):
                year = 2000 + employment * 2
                principal = PRINCIPALS.get(index) if employment == TENURES_PER_PERSON - 1 else None
                relation = {}
                if principal is not None:
                    principal_name = f"合成档案{principal:04}"
                    relation = {
                        "role_type": "secretary",
                        "explicit_principal_name": principal_name,
                        "source_quote": f"合成档案{index:04}曾任{principal_name}的秘书。",
                    }
                write_tenure(
                    conn,
                    person,
                    identifier("tenure", index * TENURES_PER_PERSON + employment),
                    {
                        "title": f"演练职务{index:04}-{employment}",
                        "org_node_id": identifier("org", index % ORG_COUNT),
                        "start_ym": year * 100 + 1,
                        "end_ym": (year + 1) * 100 + 12,
                        "rank_level": randomizer.randint(1, 11),
                        **relation,
                    },
                )
        facts_changed(conn, officials)
        counts = {
            "seed": SEED,
            "officials": conn.execute("SELECT count(*) FROM officials").fetchone()[0],
            "tenures": conn.execute("SELECT count(*) FROM tenures").fetchone()[0],
        }
        assert counts == {"seed": SEED, "officials": PEOPLE, "tenures": PEOPLE * TENURES_PER_PERSON}
    print(json.dumps(counts))


def search_input(index: int) -> tuple[str, set[str]]:
    person = (index * 53) % PEOPLE
    if index % 4 == 0:
        query = f"合成档案{person:04}"
    elif index % 4 == 1:
        query = f"别称{person:04}"
    elif index % 4 == 2:
        query = f"演练职务{person:04}-4"
    else:
        org = person % ORG_COUNT
        query = f"演练单位{org:03}"
        return "/api/search?" + urlencode({"q": query}), {
            identifier("official", sample) for sample in range(org, PEOPLE, ORG_COUNT)
        }
    return "/api/search?" + urlencode({"q": query}), {identifier("official", person)}


def timeline_input(index: int) -> tuple[str, set[str], int]:
    org = (index * 31) % ORG_COUNT
    include_descendants = index % 2 == 1
    selected = org // OFFICES_PER_CITY if include_descendants else org
    year = 2000 + index % 12
    duration = 24 + index % 13
    ends = year * 12 + duration - 1
    end_ym = (ends // 12) * 100 + ends % 12 + 1
    params = urlencode(
        {
            "org_id": identifier("city" if include_descendants else "org", selected),
            "include_descendants": str(include_descendants).lower(),
            "start_ym": year * 100 + 1,
            "end_ym": end_ym,
        }
    )
    expected = {
        identifier("official", sample)
        for sample in range(PEOPLE)
        if (sample % ORG_COUNT // OFFICES_PER_CITY if include_descendants else sample % ORG_COUNT)
        == selected
    }
    return "/api/timeline?" + params, expected, duration


def incremental_input(index: int) -> tuple[str, dict, int, str]:
    person = (index * 53) % PEOPLE
    tenure = identifier("tenure", person * TENURES_PER_PERSON)
    title = f"合成校订职务{person:04}"
    path = f"/api/officials/{identifier('official', person)}/tenures/{tenure}"
    return path, {"title": title, "end_ym": 200111}, person, tenure


def path_input(index: int, steps: int) -> tuple[str, list[str]]:
    offset, bridge = divmod(index + WARMUPS, len(BRIDGES))
    left, right = BRIDGES[bridge]
    if steps == 2:
        endpoints = (
            [left + 100 * (offset + 1), left, right]
            if offset < 9
            else [left, right, right + 100 * (offset - 8)]
        )
    else:
        endpoints = [
            left + 100 * (offset % 9 + 1),
            left,
            right,
            right + 100 * ((offset // 9 + bridge) % 9 + 1),
        ]
    if index % 2:
        endpoints.reverse()
    ids = [identifier("official", person) for person in endpoints]
    query = urlencode({"from_id": ids[0], "to_id": ids[-1], "max_hops": steps})
    return "/api/paths?" + query, ids


def check_path(body: dict, expected: list[str]) -> int:
    paths = body["paths"]
    assert len(paths) == 1, "最短路径应唯一"
    path = paths[0]
    assert [row["id"] for row in path["nodes"]] == expected
    assert len(path["edges"]) == len(expected) - 1
    for edge, left, right in zip(path["edges"], expected[:-1], expected[1:], strict=True):
        assert {edge["official_a_id"], edge["official_b_id"]} == {left, right}
        assert edge["tier"] == 1 and edge["evidence"]
        assert set(edge["matched_rules"]) == {row["rule"] for row in edge["evidence"]}
    assert sum("SECRETARY_AIDE" in edge["matched_rules"] for edge in path["edges"]) == 1
    return len(paths)


def check_increment(
    call: Callable[..., bytes], body: dict, patch: dict, person: int, tenure: str
) -> int:
    assert body["id"] == tenure and all(body[key] == value for key, value in patch.items())
    official = identifier("official", person)
    edges = json.loads(call(f"/api/officials/{official}/relations"))["items"]
    colleagues = [edge for edge in edges if "CO_ORG_TEAM" in edge["matched_rules"]]
    assert len(colleagues) == PEOPLE // ORG_COUNT - 1
    for edge in colleagues:
        side = "a" if edge["official_a_id"] == official else "b"
        assert any(
            item["rule"] == "CO_ORG_TEAM"
            and item[f"official_{side}_tenure_id"] == tenure
            and item[f"official_{side}_title"] == patch["title"]
            and (item["start_ym"], item["end_ym"], item["overlap_months"]) == (200001, 200111, 23)
            for item in edge["evidence"]
        ), "增量响应后未读到按新事实重算的共事证据"
    return len(colleagues)


def run_queries(call: Callable[..., bytes], output: Path, fixture: dict, limits: dict) -> None:
    report: dict = {"fixture": fixture, "resources": limits, "scenarios": {}}
    failed = False
    try:
        for scenario, gates in (
            ("search", (200, 800)),
            ("timeline", (200, 800)),
            ("incremental", (500, 2000)),
            ("path_2", (500, 1500)),
            ("path_3", (500, 1500)),
        ):
            samples: list[float] = []
            warmups: list[float] = []
            evidence: dict = {
                "warmup_ms": warmups,
                "samples_ms": samples,
                "result_counts": [],
                "warmup_result_counts": [],
            }
            report["scenarios"][scenario] = evidence
            for index in range(-WARMUPS, MEASUREMENTS):
                if scenario == "incremental":
                    request, patch, person, tenure = incremental_input(index)
                    args = (request, "PATCH", patch)
                elif scenario.startswith("path"):
                    request, expected = path_input(index, int(scenario[-1]))
                    args = (request,)
                else:
                    inputs = search_input if scenario == "search" else timeline_input
                    request, expected, *extra = inputs(index)
                    args = (request,)
                started = time.perf_counter_ns()
                body = call(*args)
                elapsed = (time.perf_counter_ns() - started) / 1_000_000
                payload = json.loads(body)
                if scenario == "incremental":
                    count = check_increment(call, payload, patch, person, tenure)
                elif scenario.startswith("path"):
                    count = check_path(payload, expected)
                else:
                    rows = payload["items"]
                    if {row["id"] for row in rows} != expected or len(rows) != len(expected):
                        raise AssertionError(f"{scenario} 样本 {index} 返回人物集合不正确")
                    if extra and any(
                        row["overlap_months"] != extra[0] or not row["tenures"] for row in rows
                    ):
                        raise AssertionError(f"{scenario} 样本 {index} 返回任期时长不正确")
                    count = len(rows)
                if index < 0:
                    warmups.append(elapsed)
                    evidence["warmup_result_counts"].append(count)
                else:
                    samples.append(elapsed)
                    evidence["result_counts"].append(count)
            p95 = sorted(samples)[math.ceil(0.95 * len(samples)) - 1]
            maximum = max(samples)
            passed = p95 <= gates[0] and maximum <= gates[1]
            evidence.update(
                count=len(samples),
                p50_ms=statistics.median(samples),
                p95_ms=p95,
                max_ms=maximum,
                thresholds_ms={"p95": gates[0], "max": gates[1]},
                status="pass" if passed else "fail",
            )
            print(f"{scenario}: {len(samples)} 次，P95={p95:.3f} ms，最大={maximum:.3f} ms")
            failed |= not passed
    finally:
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if failed:
        raise SystemExit("AC-10 查询超过耗时门禁")


if __name__ == "__main__":
    if sys.argv[1:] != ["seed"]:
        raise SystemExit("使用 scripts/check.sh performance <统计文件>")
    seed_database()
