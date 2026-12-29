import json
from unittest.mock import patch

import httpx

from backend.settings import RuntimeSettings
from scripts.evaluate_ingestion import (
    GOLD_FILE,
    SYNTHETIC_ENDPOINT,
    MeteredPace,
    evaluate,
    offline_reply,
    replay_payload,
)


def test_gold_offline_replay_uses_original_denominators():
    cases = json.loads(GOLD_FILE.read_text(encoding="utf-8"))
    with patch.object(httpx.HTTPTransport, "handle_request", offline_reply(cases)):
        result = evaluate(
            cases,
            RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="offline"),
            MeteredPace(0),
            "offline",
        )
    assert result["first"] == result["final"]
    assert result["final"]["schema"] == {"correct": 20, "total": 20, "rate": 1}
    assert result["final"]["dates"] == {"correct": 62, "total": 62, "rate": 1}
    assert result["final"]["split"] == {"correct": 31, "total": 31, "rate": 1}
    assert result["final"]["unsupported_rows"] == 0
    assert result["final"]["groups"] == {"correct": 27, "total": 27, "rate": 1}
    assert result["final"]["ranks"]["total"] == 27
    assert result["requests"] == 20
    assert result["ac11"] == "not-run"


def test_api_eval_stops_after_first_service_error_and_keeps_full_denominators():
    cases = json.loads(GOLD_FILE.read_text(encoding="utf-8"))
    with patch.object(httpx.HTTPTransport, "handle_request", return_value=httpx.Response(429)):
        result = evaluate(
            cases,
            RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="offline"),
            MeteredPace(0),
            "api",
        )
    assert result["requests"] == 1
    assert result["stop_reason"] == "模型接口返回 HTTP 429"
    assert result["final"]["ranks"] == {"correct": 0, "total": 27, "rate": 0}
    assert result["final"]["groups"] == {"correct": 0, "total": 27, "rate": 0}
    assert result["ac11"] == "fail"


def test_retry_and_rejection_leave_denominators_fixed_and_never_echo_bad_output():
    cases = json.loads(GOLD_FILE.read_text(encoding="utf-8"))

    def bad_reply(_transport, request):
        assert b"BAD_ASSISTANT_OUTPUT" not in request.content
        assert request.url == httpx.URL(SYNTHETIC_ENDPOINT + "/chat/completions")
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "BAD_ASSISTANT_OUTPUT"}}]}
        )

    with patch.object(httpx.HTTPTransport, "handle_request", bad_reply):
        result = evaluate(
            cases,
            RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="offline"),
            MeteredPace(0),
            "offline",
        )
    assert result["requests"] == 40
    assert result["final"]["schema"] == {"correct": 0, "total": 20, "rate": 0}
    assert result["final"]["dates"] == {"correct": 0, "total": 62, "rate": 0}
    assert result["final"]["split"] == {"correct": 0, "total": 31, "rate": 0}
    assert result["extraction_gate"] == "fail"


def test_grounded_words_with_wrong_activity_date_fail_evidence_gate():
    cases = json.loads(GOLD_FILE.read_text(encoding="utf-8"))
    replay = offline_reply(cases)
    case = next(case for case in cases if case["id"] == "succession")

    def wrong_prior_dates(transport, request):
        if json.loads(request.content)["messages"][1]["content"] != case["source"]:
            return replay(transport, request)
        payload = replay_payload(case)
        payload["tenures"][1]["start_text"] = payload["tenures"][0]["start_text"]
        payload["tenures"][1]["end_text"] = payload["tenures"][0]["end_text"]
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(payload)}}]}
        )

    with patch.object(httpx.HTTPTransport, "handle_request", wrong_prior_dates):
        result = evaluate(
            cases,
            RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="offline"),
            MeteredPace(0),
            "offline",
        )
    assert result["final"]["evidence_mismatches"] == 1
    assert result["final"]["schema"]["total"] == 20
    assert result["final"]["dates"]["total"] == 62
    assert result["final"]["split"]["total"] == 31
    assert result["extraction_gate"] == "fail"
