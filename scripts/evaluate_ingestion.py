"""研发评测。通过 python -m scripts.evaluate_ingestion 运行。"""

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from backend.ingestion_extract import Extraction, extract, proposal, ungrounded
from backend.ingestion_sources import CollectionError, Pace
from backend.outbound import OutboundURLRejected, validate_outbound_url
from backend.settings import RuntimeSettings

GOLD_FILE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ingestion_gold.json"
SYNTHETIC_ENDPOINT = "https://model.example.test/v1"


class MeteredPace(Pace):
    requests = 0

    def before_request(self) -> None:
        super().before_request()
        self.requests += 1


@dataclass
class Score:
    schema: int = 0
    dates: int = 0
    split: int = 0
    unsupported: int = 0
    evidence_mismatches: int = 0


def measure(case: dict, observed: Extraction | None, accepted: Extraction | None) -> Score:
    """评分以独立人工标注为准。未通过闸门、漏抽或拒收都保留在原分母。"""
    gold = case["rows"]
    score = Score(schema=int(observed is not None))
    seen = set()
    for row in observed.tenures if observed else ():
        keys = [
            index
            for index, expected in enumerate(gold)
            if index not in seen
            and (row.raw_org_name, row.title, row.record_kind)
            == (expected["org"], expected["title"], expected["kind"])
        ]
        if not keys or row.source_quote not in case["source"]:
            score.unsupported += 1
        elif ungrounded(row, case["source"]):
            score.evidence_mismatches += 1
        else:
            seen.add(keys[0])
    unmatched = list(accepted.tenures) if accepted else []
    for expected in gold:
        peers = [
            row
            for row in unmatched
            if (row.raw_org_name, row.title, row.record_kind)
            == (expected["org"], expected["title"], expected["kind"])
        ]
        if not peers:
            continue
        row = min(peers, key=lambda item: item.start_text != expected["start"])
        unmatched.remove(row)
        dates = proposal(row)
        score.split += 1
        score.dates += int(dates.start_ym == expected["start_ym"])
        score.dates += int(
            (dates.end_ym, dates.is_current) == (expected["end_ym"], expected["current"])
        )
    return score


def replay_payload(case: dict) -> dict:
    """夹具回放验证传输、校验和评分接线，仅作为离线正向控制。"""
    return {
        "official": {
            "name": case["name"],
            "name_quote": case["name"],
            "status": case["status"],
        },
        "tenures": [
            {
                "raw_org_name": row["org"],
                "title": row["title"],
                "record_kind": row["kind"],
                "start_text": row["start"],
                "end_text": row["end"],
                "source_quote": case["source"],
                "action": row["action"],
                "principal": row["principal"],
                "is_concurrent": case["id"] == "parallel",
                "is_acting": case["id"] in {"acting", "temporary"}
                and row["action"] in {"代市长", "挂职"},
            }
            for row in case["rows"]
        ],
    }


def offline_reply(cases: list[dict]):
    entries = {case["source"]: case for case in cases}

    def send(_transport, request: httpx.Request) -> httpx.Response:
        if request.url != httpx.URL(SYNTHETIC_ENDPOINT + "/chat/completions"):
            raise AssertionError("离线评测阻断了未指定的外部请求")
        body = json.loads(request.content)
        raw_text = body["messages"][1]["content"]
        payload = replay_payload(entries[raw_text])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(payload, ensure_ascii=False),
                        }
                    }
                ]
            },
        )

    return send


def evaluate(cases: list[dict], settings: RuntimeSettings, pace: MeteredPace, mode: str) -> dict:
    rows = sum(len(case["rows"]) for case in cases)
    employments = sum(row["kind"] == "employment" for case in cases for row in case["rows"])
    samples = []
    for case in cases:
        observed = {}
        accepted = None
        error = None
        before = pace.requests
        try:
            result = extract(settings, case["source"], pace, observe=observed.__setitem__)
            accepted, error = result.draft, result.error
        except (httpx.HTTPError, CollectionError, OutboundURLRejected):
            error = "模型请求失败或配置无法使用"
        first = observed.get(1)
        first_gated = (
            first
            if first is not None
            and first.official.name_quote in case["source"]
            and (
                first.official.name in first.official.name_quote
                and not any(ungrounded(row, case["source"]) for row in first.tenures)
            )
            else None
        )
        final = observed.get(pace.requests - before)
        samples.append(
            {
                "id": case["id"],
                "requests": pace.requests - before,
                "error": error,
                "first": vars(measure(case, first, first_gated)),
                "final": vars(measure(case, final, accepted)),
            }
        )

    def totals(phase: str) -> dict:
        numerator = {
            metric: sum(sample[phase][metric] for sample in samples) for metric in vars(Score())
        }

        def ratio(metric: str, denominator: int) -> dict:
            correct = numerator[metric]
            return {"correct": correct, "total": denominator, "rate": correct / denominator}

        return {
            "schema": ratio("schema", len(cases)),
            "dates": ratio("dates", rows * 2),
            "split": ratio("split", rows),
            "evidence_mismatches": numerator["evidence_mismatches"],
            "unsupported_rows": numerator["unsupported"],
            "groups": {"status": "not-run", "total": employments},
            "ranks": {"status": "not-run", "total": employments},
        }

    final = totals("final")
    passed = (
        final["schema"]["rate"] == 1
        and final["dates"]["rate"] >= 0.95
        and final["split"]["rate"] >= 0.95
        and final["unsupported_rows"] == 0
        and final["evidence_mismatches"] == 0
    )
    return {
        "mode": mode,
        "model": settings.llm_model,
        "requests": pace.requests,
        "samples": samples,
        "first": totals("first"),
        "final": final,
        "extraction_gate": "pass" if passed else "fail",
        "ac11": "not-run" if passed else "fail",
    }


def api_settings() -> RuntimeSettings:
    url = os.environ.get("INGESTION_EVAL_BASE_URL", "")
    model = os.environ.get("INGESTION_EVAL_MODEL", "")
    if not url or not model or "deepseek" in (url + model).casefold():
        raise SystemExit("须明确设置获批的非 DeepSeek 服务地址与模型")
    try:
        normalized = validate_outbound_url(url)
        if urlsplit(normalized).query:
            raise OutboundURLRejected("服务地址不接受查询参数")
    except OutboundURLRejected:
        raise SystemExit("评测服务地址格式不正确或未经批准") from None
    return RuntimeSettings(
        llm_base_url=normalized,
        llm_model=model,
        llm_api_key=os.environ.get("INGESTION_EVAL_API_KEY") or None,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="履历抽取黄金评测")
    parser.add_argument("--mode", choices=("offline", "api"), default="offline")
    parser.add_argument("--confirm-approved-model", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(GOLD_FILE.read_text(encoding="utf-8"))
    if args.mode == "offline":
        settings = RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="offline-gold-replay")
        with patch.object(httpx.HTTPTransport, "handle_request", offline_reply(cases)):
            report = evaluate(cases, settings, MeteredPace(0), "offline")
    else:
        if not args.confirm_approved_model:
            parser.error("真实测评须显式确认使用已获批的非 DeepSeek 模型")
        report = evaluate(cases, api_settings(), MeteredPace(1.5), "api")
    result = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)
    return int(report["extraction_gate"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
