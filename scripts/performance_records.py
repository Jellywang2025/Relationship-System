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


def run_queries(get: Callable[[str], bytes], output: Path, fixture: dict, limits: dict) -> None:
    report: dict = {"fixture": fixture, "resources": limits, "scenarios": {}}
    failed = False
    try:
        for scenario in ("search", "timeline"):
            inputs = search_input if scenario == "search" else timeline_input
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
                request, expected, *extra = inputs(index)
                started = time.perf_counter_ns()
                body = get(request)
                elapsed = (time.perf_counter_ns() - started) / 1_000_000
                rows = json.loads(body)["items"]
                if {row["id"] for row in rows} != expected or len(rows) != len(expected):
                    raise AssertionError(f"{scenario} 样本 {index} 返回人物集合不正确")
                if extra and any(
                    row["overlap_months"] != extra[0] or not row["tenures"] for row in rows
                ):
                    raise AssertionError(f"{scenario} 样本 {index} 返回任期时长不正确")
                if index < 0:
                    warmups.append(elapsed)
                    evidence["warmup_result_counts"].append(len(rows))
                else:
                    samples.append(elapsed)
                    evidence["result_counts"].append(len(rows))
            p95 = sorted(samples)[math.ceil(0.95 * len(samples)) - 1]
            maximum = max(samples)
            passed = p95 <= 200 and maximum <= 800
            evidence.update(
                count=len(samples),
                p50_ms=statistics.median(samples),
                p95_ms=p95,
                max_ms=maximum,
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
