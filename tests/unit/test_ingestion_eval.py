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
    assert result["final"]["groups"]["status"] == "not-run"
    assert result["requests"] == 20
    assert result["ac11"] == "not-run"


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
