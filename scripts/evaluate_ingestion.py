"""研发评测。通过 python -m scripts.evaluate_ingestion 运行。"""

import argparse
import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from backend.ingestion_extract import (
    OPEN_END,
    Extraction,
    activity_fragments,
    activity_spans,
    appointment_mentions,
    date_value,
    dates_at_appointment,
    evidence_issues,
    extract,
    normalize_extraction,
    proposal,
    title_pattern,
    ungrounded,
)
from backend.ingestion_sources import CollectionError, Pace
from backend.outbound import OutboundURLRejected, validate_outbound_url
from backend.rank_reference import read_reference
from backend.records_models import normalize_short_name
from backend.relations_tenure import preview_groups, rank_suggestion
from backend.settings import RuntimeSettings

GOLD_FILE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ingestion_gold.json"
SYNTHETIC_ENDPOINT = "https://model.example.test/v1"
REDACTED = "〔未定位到原文〕"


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
    duplicates: int = 0
    mispaired: int = 0
    extra: int = 0
    missing: int = 0
    unverifiable: int = 0
    activities: list[dict] = field(default_factory=list)

    def report(self) -> dict:
        return {**vars(self), "hallucinated": self.unsupported, "org_title_split": self.split}


@dataclass(frozen=True)
class Activity:
    org: tuple[int, int]
    title: tuple[int, int]

    def overlaps(self, other: "Activity") -> bool:
        return all(
            max(left[0], right[0]) < min(left[1], right[1])
            for left, right in ((self.org, other.org), (self.title, other.title))
        )

    def extent(self) -> tuple[int, int]:
        return min(self.org[0], self.title[0]), max(self.org[1], self.title[1])


def locate_activity(
    source: str, org: str, title: str, start: str | None, end: str | None, quote: str = ""
) -> Activity | None:
    """从原文定位机构、岗位和日期语境。引文优先，日期只用于区分同名活动。"""
    quotes = [match.span() for match in re.finditer(re.escape(quote), source)] if quote else []
    candidates = []
    start_ym, end_ym, current = date_value(start), date_value(end), end in OPEN_END
    for offset, fragment in activity_spans(source):
        for mention in appointment_mentions(fragment, org, title):
            activity = Activity(
                (offset + mention.org[0], offset + mention.org[1]),
                (offset + mention.role[0], offset + mention.role[1]),
            )
            begin, finish = activity.extent()
            cited = any(left <= begin and finish <= right for left, right in quotes)
            dated = dates_at_appointment(mention, start_ym, end_ym, current)
            starts_here = dates_at_appointment(mention, start_ym, None, False)
            ends_here = dates_at_appointment(mention, None, end_ym, current)
            candidates.append(
                ((not cited, not dated, not starts_here, not ends_here, begin), activity)
            )
    return min(candidates, key=lambda candidate: candidate[0])[1] if candidates else None


def measure(
    case: dict,
    observed: Extraction | None,
    accepted: Extraction | None,
    reference: str,
    *,
    legacy_redacted: bool = False,
) -> Score:
    """评分以独立人工标注为准。未通过闸门、漏抽或拒收都保留在原分母。"""
    observed = normalize_extraction(observed) if observed else None
    accepted = normalize_extraction(accepted) if accepted else None
    gold, source = case["rows"], case["source"]
    score = Score(schema=int(observed is not None))
    anchors = [
        locate_activity(source, row["org"], row["title"], row["start"], row["end"]) for row in gold
    ]
    accepted_rows = list(accepted.tenures) if accepted else []
    proposals = [proposal(row).model_dump() for row in accepted_rows]
    for row, predicted in zip(accepted_rows, proposals, strict=True):
        predicted["rank_level"] = rank_suggestion(predicted, None, reference, action=row.action)
    preview_groups(proposals)
    aligned = {}
    consumed: list[Activity] = []
    matched = set()
    for index, row in enumerate(observed.tenures if observed else []):
        if legacy_redacted and REDACTED in (
            row.raw_org_name,
            row.title,
            row.start_text,
            row.end_text,
            row.action,
            row.source_quote,
        ):
            score.activities.append(
                {"prediction": index, "expected": None, "status": "unverifiable"}
            )
            score.unverifiable += 1
            continue
        activity = locate_activity(
            source, row.raw_org_name, row.title, row.start_text, row.end_text, row.source_quote
        )
        issues = evidence_issues(row, source)
        evidence_error = bool(issues)
        detail = {
            "prediction": index,
            "expected": None,
            "source_span": activity.extent() if activity else None,
            "evidence_error": evidence_error,
            "evidence_issues": issues,
            "accepted": index < len(proposals),
        }
        score.activities.append(detail)
        if activity is None:
            wrong_org = row.raw_org_name in source and any(
                anchor and max(match.start(), anchor.title[0]) < min(match.end(), anchor.title[1])
                for match in title_pattern(row.title).finditer(source)
                for anchor in anchors
            )
            if wrong_org:
                detail.update(status="mispaired", evidence_error=True)
                issues.append("org_role_pair")
                score.mispaired += 1
                score.evidence_mismatches += 1
                continue
            detail["status"] = "hallucinated"
            score.unsupported += 1
            continue
        peers = [i for i, anchor in enumerate(anchors) if anchor and activity.overlaps(anchor)]
        if evidence_error:
            score.evidence_mismatches += 1
        if any(activity.overlaps(previous) for previous in consumed) or any(
            i in matched for i in peers
        ):
            detail["status"] = "duplicate"
            score.duplicates += 1
            continue
        consumed.append(activity)
        if not peers:
            same_role = any(
                anchor
                and max(activity.title[0], anchor.title[0])
                < min(activity.title[1], anchor.title[1])
                for anchor in anchors
            )
            detail["status"] = "mispaired" if same_role else "extra"
            score.mispaired += int(same_role)
            if same_role and not evidence_error:
                detail["evidence_error"] = True
                issues.append("org_role_pair")
                score.evidence_mismatches += 1
            score.extra += 1
            continue
        gold_index = peers[0]
        expected = gold[gold_index]
        detail.update(status="matched", expected=gold_index)
        matched.add(gold_index)
        if not detail["accepted"] or evidence_error:
            continue
        predicted = proposals[index]
        aligned[index] = gold_index
        detail["org_title_split"] = (row.raw_org_name, row.title) == (
            expected["org"],
            expected["title"],
        )
        detail["kind_match"] = row.record_kind == expected["kind"]
        detail["start_match"] = predicted["start_ym"] == expected["start_ym"]
        detail["end_match"] = (predicted["end_ym"], predicted["is_current"]) == (
            expected["end_ym"],
            expected["current"],
        )
        detail["predicted_dates"] = [
            predicted["start_ym"],
            predicted["end_ym"],
            predicted["is_current"],
        ]
        score.split += int(detail["org_title_split"])
        score.dates += int(detail["start_match"]) + int(detail["end_match"])
    for gold_index in sorted(set(range(len(gold))) - matched):
        anchor = anchors[gold_index]
        score.activities.append(
            {
                "expected": gold_index,
                "prediction": None,
                "status": "missing",
                "source_span": anchor.extent() if anchor else None,
            }
        )
        score.missing += 1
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
        detail = score.activities[index]
        detail["group_members"] = group["rows"]
        detail["group_match"] = {
            aligned.get(member) for member in group["rows"]
        } == expected_members
        detail["predicted_rank"] = group["max_rank_level"]
        detail["rank_match"] = group["max_rank_level"] == expected["rank"]
        score.groups += int(detail["group_match"])
        score.ranks += int(detail["rank_match"])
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
                "is_concurrent": any(
                    re.search(r"兼任|兼(?=[\u3400-\u9fff])|同时|同期", fragment)
                    for fragment in activity_fragments(case["source"], row["org"], row["title"])
                ),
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
                record[key] = REDACTED
    return data


def first_accepted(draft: Extraction | None, source: str) -> Extraction | None:
    draft = normalize_extraction(draft) if draft else None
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
        service_error = False
        before = pace.requests
        try:
            result = extract(settings, case["source"], pace, observe=observed.__setitem__)
            accepted, error = result.draft, result.error
        except (httpx.HTTPError, CollectionError, OutboundURLRejected) as exc:
            service_error = True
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
            "service_error": service_error,
            "first": observed[1].model_dump() if 1 in observed else None,
            "final": observed[count].model_dump() if count in observed else None,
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


def safe_error(error: str | None) -> str | None:
    if (
        error is None
        or error
        in {
            "抽取结果未通过结构或原文核验，请人工核对或重新解析",
            "模型请求失败或配置无法使用",
        }
        or re.fullmatch(r"模型接口返回 HTTP [1-5][0-9]{2}", error)
    ):
        return error
    return "原错误已脱敏"


def phase_state(
    draft: Extraction | None,
    accepted: Extraction | None,
    *,
    executed: bool,
    service_error: bool,
    unverifiable: bool,
) -> str:
    if not executed:
        return "not_run"
    if service_error:
        return "service_error"
    if draft is None:
        return "invalid_schema"
    if not draft.tenures:
        return "empty"
    if unverifiable:
        return "redacted_unverifiable"
    return "accepted" if accepted is not None else "rejected"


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
    safe_predictions = {}
    correction_requests = 0
    for case in cases:
        stored = predictions.get(case["id"], {})
        count = stored.get("requests", 0)
        corrections = max(count - 1, 0)
        correction_requests += corrections
        error = safe_error(stored.get("error")) if stored else "未执行"
        service_error = stored.get("service_error", bool(error and error.startswith("模型")))
        raw_first = Extraction.model_validate(stored["first"]) if stored.get("first") else None
        raw_final = Extraction.model_validate(stored["final"]) if stored.get("final") else None
        first = (
            Extraction.model_validate(stored["first_normalized"])
            if stored.get("first_normalized")
            else raw_first
        )
        final = (
            Extraction.model_validate(stored["final_normalized"])
            if stored.get("final_normalized")
            else raw_final
        )
        first_gated = first_accepted(first, case["source"])
        accepted = (
            first_accepted(final, case["source"])
            if stored.get("accepted") or (mode == "replay" and not service_error)
            else None
        )
        first_score = measure(
            case,
            first,
            first_gated,
            settings.rank_reference,
            legacy_redacted=mode == "replay" and "first_normalized" not in stored,
        )
        final_score = measure(
            case,
            final,
            accepted,
            settings.rank_reference,
            legacy_redacted=mode == "replay" and "final_normalized" not in stored,
        )
        if stored:
            snapshot = {
                "requests": count,
                "error": error,
                "first": safe_prediction(raw_first, case["source"]),
                "final": safe_prediction(raw_final, case["source"]),
                "accepted": stored.get("accepted", False),
                "service_error": service_error,
            }
            for phase, draft, score in (
                ("first", first, first_score),
                ("final", final, final_score),
            ):
                if draft is not None and not score.unverifiable:
                    snapshot[f"{phase}_normalized"] = safe_prediction(
                        normalize_extraction(draft), case["source"]
                    )
            safe_predictions[case["id"]] = snapshot
        samples.append(
            {
                "id": case["id"],
                "requests": count if mode != "replay" else 0,
                "correction_requests": corrections if mode != "replay" else 0,
                "origin_requests": count if mode == "replay" else None,
                "error": error,
                "first_state": phase_state(
                    first,
                    first_gated,
                    executed=bool(stored),
                    service_error=service_error and count <= 1,
                    unverifiable=bool(first_score.unverifiable),
                ),
                "final_state": phase_state(
                    final,
                    accepted,
                    executed=bool(stored),
                    service_error=service_error,
                    unverifiable=bool(final_score.unverifiable),
                ),
                "denominators": {
                    "schema": 1,
                    "dates": 2 * len(case["rows"]),
                    "org_title_split": len(case["rows"]),
                    "groups": sum(row["kind"] == "employment" for row in case["rows"]),
                    "ranks": sum(row["kind"] == "employment" for row in case["rows"]),
                },
                "first": first_score.report(),
                "final": final_score.report(),
            }
        )

    def totals(phase: str) -> dict:
        numerator = {
            metric: sum(sample[phase][metric] for sample in samples)
            for metric in vars(Score())
            if metric != "activities"
        }

        def ratio(metric: str, denominator: int) -> dict:
            correct = numerator[metric]
            return {
                "correct": correct,
                "total": denominator,
                "rate": correct / denominator if denominator else None,
            }

        return {
            "schema": ratio("schema", len(cases)),
            "dates": ratio("dates", rows * 2),
            "split": ratio("split", rows),
            "org_title_split": ratio("split", rows),
            "evidence_mismatches": numerator["evidence_mismatches"],
            "unsupported_rows": numerator["unsupported"],
            "hallucinated": numerator["unsupported"],
            "hallucination": {
                "count": numerator["unsupported"],
                "observed_rows": sum(
                    item["prediction"] is not None
                    for sample in samples
                    for item in sample[phase]["activities"]
                ),
            },
            "duplicates": numerator["duplicates"],
            "mispaired": numerator["mispaired"],
            "extra": numerator["extra"],
            "missing": numerator["missing"],
            "unverifiable": numerator["unverifiable"],
            "groups": ratio("groups", employments),
            "ranks": ratio("ranks", employments),
        }

    final = totals("final")
    passed = (
        final["schema"]["rate"] == 1
        and (final["dates"]["rate"] or 0) >= 0.95
        and (final["split"]["rate"] or 0) >= 0.95
        and final["unsupported_rows"] == 0
        and final["evidence_mismatches"] == 0
        and final["duplicates"] == 0
        and final["unverifiable"] == 0
    )
    derived = (final["groups"]["rate"] or 0) >= 0.9 and (final["ranks"]["rate"] or 0) >= 0.9
    fully_passed = passed and derived and not stop_reason
    return {
        "mode": mode,
        "model": settings.llm_model,
        "requests": requests,
        "external_requests": requests if mode == "api" else 0,
        "correction_requests": correction_requests if mode != "replay" else 0,
        "origin_correction_requests": correction_requests if mode == "replay" else None,
        "stop_reason": safe_error(stop_reason),
        "predictions": safe_predictions,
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


def eval_reference(reference: str, catalog: Path) -> str:
    """叠加评测用的机构元数据，同名与别名冲突由使用者提供的参考优先。"""
    if not catalog.is_file():
        return reference
    policy = read_reference(reference)
    configured = policy.get("organizations")
    organizations = [
        dict(entry)
        for entry in (configured if isinstance(configured, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    ]
    by_name = {normalize_short_name(entry["name"]): entry for entry in organizations}
    occupied = set(by_name)
    for entry in organizations:
        aliases = entry.get("aliases")
        if isinstance(aliases, list):
            occupied.update(
                normalize_short_name(alias) for alias in aliases if isinstance(alias, str)
            )
    for entry in json.loads(catalog.read_text(encoding="utf-8"))["organizations"]:
        name = normalize_short_name(entry["name"])
        aliases = [
            alias for alias in entry["aliases"] if normalize_short_name(alias) not in occupied
        ]
        if name in by_name:
            current = by_name[name]
            original = current.get("aliases")
            current["aliases"] = [*(original if isinstance(original, list) else []), *aliases]
        elif name not in occupied:
            organizations.append({**entry, "aliases": aliases})
    return json.dumps({**policy, "organizations": organizations}, ensure_ascii=False)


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
    reference = eval_reference(reference, GOLD_FILE.with_name("ingestion_organizations.json"))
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
        report["origin_mode"] = prior.get("origin_mode", prior.get("mode"))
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
