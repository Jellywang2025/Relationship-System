"""研发评测。通过 python -m scripts.evaluate_ingestion 运行。"""

import argparse
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from backend.ingestion_extract import Extraction, extract, proposal, ungrounded
from backend.ingestion_sources import CollectionError, Pace
from backend.outbound import OutboundURLRejected, validate_outbound_url
from backend.relations_tenure import preview_groups, rank_suggestion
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
    groups: int = 0
    ranks: int = 0


def measure(
    case: dict, observed: Extraction | None, accepted: Extraction | None, reference: str
) -> Score:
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
    accepted_rows = list(accepted.tenures) if accepted else []
    proposals = [proposal(row).model_dump() for row in accepted_rows]
    for row, predicted in zip(accepted_rows, proposals, strict=True):
        predicted["rank_level"] = rank_suggestion(predicted, None, reference, action=row.action)
    preview_groups(proposals)
    unmatched = list(enumerate(accepted_rows))
    aligned = {}
    for gold_index, expected in enumerate(gold):
        peers = [
            (index, row)
            for index, row in unmatched
            if (row.raw_org_name, row.title, row.record_kind)
            == (expected["org"], expected["title"], expected["kind"])
        ]
        if not peers:
            continue
        index, row = min(peers, key=lambda item: item[1].start_text != expected["start"])
        unmatched.remove((index, row))
        dates = proposals[index]
        aligned[index] = gold_index
        score.split += 1
        score.dates += int(dates["start_ym"] == expected["start_ym"])
        score.dates += int(
            (dates["end_ym"], dates["is_current"]) == (expected["end_ym"], expected["current"])
        )
    for index, gold_index in aligned.items():
        expected = gold[gold_index]
        if expected["kind"] != "employment":
            continue
        group = proposals[index].get("group_preview")
        if not group:
            continue
        expected_members = {
            i
            for i, entry in enumerate(gold)
            if entry["kind"] == "employment" and entry["group"] == expected["group"]
        }
        score.groups += int({aligned.get(member) for member in group["rows"]} == expected_members)
        score.ranks += int(group["max_rank_level"] == expected["rank"])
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


def safe_prediction(draft: Extraction | None, source: str) -> dict | None:
    """只保留合成原文内的文本和评测所需枚举，原文外字符串统一脱敏。"""
    if draft is None:
        return None
    data = draft.model_dump()
    for record in [data["official"], *data["tenures"]]:
        for key, value in record.items():
            if (
                isinstance(value, str)
                and key not in {"status", "record_kind", "role_type"}
                and value not in source
            ):
                record[key] = "〔未定位到原文〕"
    return data


def first_accepted(draft: Extraction | None, source: str) -> Extraction | None:
    if (
        draft is not None
        and draft.official.name_quote in source
        and draft.official.name in draft.official.name_quote
        and not any(ungrounded(row, source) for row in draft.tenures)
    ):
        return draft
    return None


def evaluate(cases: list[dict], settings: RuntimeSettings, pace: MeteredPace, mode: str) -> dict:
    predictions = {}
    stop_reason = None
    for case in cases:
        observed = {}
        accepted = None
        error = None
        before = pace.requests
        try:
            result = extract(settings, case["source"], pace, observe=observed.__setitem__)
            accepted, error = result.draft, result.error
        except (httpx.HTTPError, CollectionError, OutboundURLRejected) as exc:
            error = (
                str(exc)
                if isinstance(exc, CollectionError) and str(exc).startswith("模型接口返回 HTTP ")
                else "模型请求失败或配置无法使用"
            )
            if mode == "api":
                stop_reason = error
        count = pace.requests - before
        predictions[case["id"]] = {
            "requests": count,
            "error": error,
            "first": safe_prediction(observed.get(1), case["source"]),
            "final": safe_prediction(observed.get(count), case["source"]),
            "accepted": accepted is not None,
        }
        if stop_reason:
            break
    return score_predictions(
        cases,
        settings,
        mode,
        predictions,
        stop_reason=stop_reason,
        requests=pace.requests,
    )


def score_predictions(
    cases: list[dict],
    settings: RuntimeSettings,
    mode: str,
    predictions: dict,
    *,
    stop_reason: str | None,
    requests: int,
) -> dict:
    rows = sum(len(case["rows"]) for case in cases)
    employments = sum(row["kind"] == "employment" for case in cases for row in case["rows"])
    samples = []
    for case in cases:
        stored = predictions.get(case["id"], {})
        first = Extraction.model_validate(stored["first"]) if stored.get("first") else None
        final = Extraction.model_validate(stored["final"]) if stored.get("final") else None
        first_gated = first_accepted(first, case["source"])
        accepted = first_accepted(final, case["source"]) if stored.get("accepted") else None
        samples.append(
            {
                "id": case["id"],
                "requests": stored.get("requests", 0) if mode != "replay" else 0,
                "error": stored.get("error") if stored else "未执行",
                "first": vars(measure(case, first, first_gated, settings.rank_reference)),
                "final": vars(measure(case, final, accepted, settings.rank_reference)),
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
            "groups": ratio("groups", employments),
            "ranks": ratio("ranks", employments),
        }

    final = totals("final")
    passed = (
        final["schema"]["rate"] == 1
        and final["dates"]["rate"] >= 0.95
        and final["split"]["rate"] >= 0.95
        and final["unsupported_rows"] == 0
        and final["evidence_mismatches"] == 0
    )
    derived = final["groups"]["rate"] >= 0.9 and final["ranks"]["rate"] >= 0.9
    fully_passed = passed and derived and not stop_reason
    return {
        "mode": mode,
        "model": settings.llm_model,
        "requests": requests,
        "stop_reason": stop_reason,
        "predictions": predictions,
        "samples": samples,
        "first": totals("first"),
        "final": final,
        "extraction_gate": "pass" if passed else "fail",
        "derivation_gate": "pass" if derived else "fail",
        "ac11": ("pass" if fully_passed else "fail") if mode == "api" else "not-run",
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
    parser.add_argument("--mode", choices=("offline", "api", "replay"), default="offline")
    parser.add_argument("--confirm-approved-model", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--predictions", type=Path, help="用已有评测报告离线复算")
    parser.add_argument(
        "--rank-reference", type=Path, help="可选的已核对定级表，与审核使用相同格式"
    )
    args = parser.parse_args()
    cases = json.loads(GOLD_FILE.read_text(encoding="utf-8"))
    reference = (
        args.rank_reference.read_text(encoding="utf-8")
        if args.rank_reference
        else RuntimeSettings().rank_reference
    )
    if args.mode == "offline":
        settings = RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="offline-gold-replay")
        with patch.object(httpx.HTTPTransport, "handle_request", offline_reply(cases)):
            report = evaluate(
                cases, replace(settings, rank_reference=reference), MeteredPace(0), "offline"
            )
    elif args.mode == "replay":
        if not args.predictions:
            parser.error("离线复算需要 --predictions 指定已有评测报告")
        prior = json.loads(args.predictions.read_text(encoding="utf-8"))
        report = score_predictions(
            cases,
            RuntimeSettings(llm_model=prior["model"], rank_reference=reference),
            "replay",
            prior["predictions"],
            stop_reason=prior["stop_reason"],
            requests=0,
        )
        report["origin_requests"] = prior.get("origin_requests", prior["requests"])
    else:
        if not args.confirm_approved_model:
            parser.error("真实测评须显式确认使用已获批的非 DeepSeek 模型")
        report = evaluate(
            cases, replace(api_settings(), rank_reference=reference), MeteredPace(1.5), "api"
        )
    result = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)
    gates = (
        ("extraction_gate", "derivation_gate", "ac11")
        if args.mode == "api"
        else ("extraction_gate", "derivation_gate")
    )
    return int(any(report[gate] != "pass" for gate in gates))


if __name__ == "__main__":
    raise SystemExit(main())
