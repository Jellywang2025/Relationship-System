import json

import httpx
import pytest

from backend.ingestion_extract import Extraction
from backend.rank_reference import rank_suggestion
from backend.settings import RuntimeSettings
from scripts import evaluate_ingestion as evaluation
from scripts.evaluate_ingestion import SYNTHETIC_ENDPOINT, MeteredPace, evaluate, measure

PERSON = "苏棠砾"
ORG = "陨杉县档案局"
TITLE = "副局长"
SOURCE = f"{PERSON}，2013年2月至2016年8月任{ORG}{TITLE}。"


def fact(org=ORG, title=TITLE, **fields):
    return {
        "org": org,
        "title": title,
        "kind": "employment",
        "start": "2013年2月",
        "end": "2016年8月",
        "start_ym": 201302,
        "end_ym": 201608,
        "current": False,
        "group": "a",
        "rank": 2,
        "action": None,
        "principal": None,
        **fields,
    }


def prediction(org=ORG, title=TITLE, **fields):
    return {
        "raw_org_name": org,
        "title": title,
        "start_text": "2013年2月",
        "end_text": "2016年8月",
        "source_quote": SOURCE,
        **fields,
    }


def material(rows, source=SOURCE):
    return {"id": "invented", "name": PERSON, "status": "unknown", "source": source, "rows": rows}


def response(*rows):
    return {"official": {"name": PERSON, "name_quote": PERSON}, "tenures": list(rows)}


def test_grounded_boundary_error_does_not_erase_the_other_metrics():
    case = material([fact()])
    draft = Extraction.model_validate(response(prediction("档案局")))
    reference = json.dumps({"档案局": {TITLE: 2}})

    result = measure(case, draft, draft, reference)

    assert result.unsupported == 0
    assert result.split == 0
    assert result.dates == 2
    assert result.groups == result.ranks == 1
    without_alias = measure(case, draft, draft, RuntimeSettings().rank_reference)
    assert without_alias.ranks == 0


def transport(body):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})


def local_settings(**fields):
    return RuntimeSettings(llm_base_url=SYNTHETIC_ENDPOINT, llm_model="fictional", **fields)


def test_extraction_and_legacy_replay_share_title_cleanup_without_model_metadata(
    monkeypatch, tmp_path
):
    raw = response(prediction(title=ORG + TITLE))
    case = material([fact()])
    reference = json.dumps({"organizations": [{"name": "仿真机构目录专用标记", "admin_level": 3}]})
    sent = []

    def reply(_transport, request):
        assert request.url == httpx.URL(SYNTHETIC_ENDPOINT + "/chat/completions")
        sent.append(json.loads(request.content)["messages"])
        return transport(raw)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    original = evaluate([case], local_settings(rank_reference=reference), MeteredPace(0), "offline")
    assert len(sent) == 1
    assert sent[0][1]["content"] == SOURCE
    assert "仿真机构目录专用标记" not in sent[0][0]["content"]
    assert original["final"]["org_title_split"]["correct"] == 1
    assert original["predictions"][case["id"]]["first"]["tenures"][0]["title"] == ORG + TITLE

    gold_file, previous, replay = [
        tmp_path / name for name in ("gold.json", "previous.json", "replay.json")
    ]
    gold_file.write_text(json.dumps([case]), encoding="utf-8")
    previous.write_text(
        json.dumps(
            {
                "model": "fictional",
                "requests": 1,
                "stop_reason": None,
                "predictions": {
                    case["id"]: {"requests": 1, "first": raw, "final": raw, "accepted": True}
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(evaluation, "GOLD_FILE", gold_file)
    monkeypatch.setattr(
        "sys.argv",
        ["eval", "--mode", "replay", "--predictions", str(previous), "--output", str(replay)],
    )
    assert evaluation.main() == 0
    report = json.loads(replay.read_text(encoding="utf-8"))
    assert len(sent) == 1
    assert report["origin_requests"] == 1
    assert report["ac11"] == "not-run"
    assert report["requests"] == 0


@pytest.mark.parametrize(
    ("title", "action", "expected"),
    [
        ("副局长", None, 4),
        ("联络科科长", None, 3),
        ("联络科副科长", None, 2),
        ("副局长", "借调", 0),
        ("联络科科长", "挂职", 0),
    ],
)
def test_confirmed_org_level_and_clear_post_determine_only_regular_ranks(title, action, expected):
    org = "鸾汀市协调事务局"
    reference = json.dumps({"organizations": [{"name": org, "admin_level": 5, "node_type": "org"}]})
    row = {
        "raw_org_name": org,
        "title": title,
        "record_kind": "employment",
        "source_quote": f"任{org}{title}。",
        "role_type": "other",
    }
    assert rank_suggestion(row, None, reference, action=action) == expected
    if expected:
        assert rank_suggestion(row, None, "{}", action=action) == 0


def test_eval_catalog_uses_predicted_alias_and_explicit_catalog_takes_precedence(
    monkeypatch, tmp_path
):
    org = "弥苇市协同事务局"
    alias = "弥苇协同局"
    case = material(
        [fact(alias, "副局长", rank=4)], f"{PERSON}，2013年2月至2016年8月任{alias}副局长。"
    )
    gold = tmp_path / "gold.json"
    gold.write_text(json.dumps([case]), encoding="utf-8")
    catalog = tmp_path / "ingestion_organizations.json"
    catalog.write_text(
        json.dumps(
            {
                "organizations": [
                    {
                        "name": org,
                        "aliases": [alias],
                        "admin_level": 5,
                        "node_type": "org",
                        "scope": "地级",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    custom = tmp_path / "custom.json"
    custom.write_text(
        json.dumps(
            {
                "organizations": [
                    {
                        "name": org,
                        "aliases": [alias],
                        "admin_level": 3,
                        "node_type": "org",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "report.json"
    monkeypatch.setattr(evaluation, "GOLD_FILE", gold)
    argv = ["eval", "--mode", "offline", "--output", str(output)]
    monkeypatch.setattr("sys.argv", argv)
    assert evaluation.main() == 0
    monkeypatch.setattr("sys.argv", [*argv, "--rank-reference", str(custom)])
    assert evaluation.main() == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["final"]["ranks"]["correct"] == 0


def test_dated_offices_align_by_source_and_keep_duplicate_missing_and_wrong_dates_visible():
    source = (
        f"{PERSON}，2013年2月至2016年8月任{ORG}副局长、兼任督导室主任；"
        f"2016年8月至2019年10月任{ORG}局长；2020年3月再任{ORG}副局长。"
    )
    case = material(
        [
            fact(),
            fact(title="督导室主任"),
            fact(
                title="局长",
                start="2016年8月",
                end="2019年10月",
                start_ym=201608,
                end_ym=201910,
                group="b",
                rank=3,
            ),
            fact(start="2020年3月", end=None, start_ym=202003, end_ym=None, group="c"),
        ],
        source,
    )
    draft = Extraction.model_validate(
        response(
            prediction(start_text="2020年3月", end_text=None, source_quote=source),
            prediction(source_quote=source),
            prediction(source_quote=source),
            prediction(title="局长", source_quote=source),
            prediction(title="研究专员", source_quote=source),
        )
    )
    result = measure(case, draft, None, RuntimeSettings().rank_reference)
    assert [item["status"] for item in result.activities] == [
        "matched",
        "matched",
        "duplicate",
        "matched",
        "hallucinated",
        "missing",
    ]
    assert [item["expected"] for item in result.activities[:4]] == [3, 0, None, 2]
    assert (
        result.unsupported == result.evidence_mismatches == result.duplicates == result.missing == 1
    )
    assert result.dates == result.groups == result.ranks == 0


def test_service_failure_and_empty_output_are_distinct_and_keep_original_denominators(monkeypatch):
    first = material([fact()])
    settings = local_settings()
    replies = iter((transport(response()), httpx.Response(429)))

    def send(_transport, _request):
        return next(replies)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    result = evaluate(
        [first, {**first, "id": "second"}, {**first, "id": "third"}],
        settings,
        MeteredPace(0),
        "api",
    )
    assert result["requests"] == 2
    assert result["samples"][0]["final_state"] == "empty"
    assert result["samples"][1]["final_state"] == "service_error"
    assert result["samples"][2]["final_state"] == "not_run"
    assert result["final"]["dates"]["total"] == 6
    assert result["final"]["schema"]["correct"] == 1
    assert result["ac11"] == "fail"


def test_concurrent_roles_keep_group_scoring_independent_of_title_boundaries():
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长，兼任联络科科长。"
    case = material([fact(rank=3), fact(title="联络科科长", rank=3)], source)
    draft = Extraction.model_validate(
        response(
            prediction("档案局", source_quote=source),
            prediction(title="联络科科长", source_quote=source, is_concurrent=True),
        )
    )
    reference = json.dumps({"ranks": {"档案局": {TITLE: 2}, ORG: {"联络科科长": 3}}})
    result = measure(case, draft, draft, reference)
    assert (result.split, result.dates, result.groups, result.ranks) == (1, 4, 2, 2)


@pytest.mark.parametrize(
    ("separator", "action", "issue"),
    [
        ("、", "兼", None),
        ("、苇砚科审计员、", "兼", None),
        ("、", "兼袅汀处主管", "action"),
        ("、任", "兼", "dates"),
        ("、2019年1月任", "兼", "dates"),
    ],
)
def test_evidence_for_listed_concurrent_post(monkeypatch, separator, action, issue):
    org, title = "鹭瓷处", "专员"
    source = f"{PERSON}，2013年2月至2016年8月任澄荻室主任，兼袅汀处主管{separator}{org}{title}。"
    raw = response(prediction(org, title, source_quote=source, action=action, is_concurrent=True))
    draft = Extraction.model_validate(raw)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(raw))
    extracted = evaluation.extract(local_settings(), source, MeteredPace(0))
    expected = [fact(org, title)] if issue is None else []
    score = measure(material(expected, source), draft, extracted.draft, "{}")

    assert score.activities[0]["evidence_issues"] == ([issue] if issue else [])
    if issue:
        assert extracted.draft is None
    else:
        assert extracted.attempts == 1
        assert (score.split, score.dates) == (1, 2)
        assert score.activities[0]["source_span"] == (source.index(org), source.index(title) + 2)


@pytest.mark.parametrize(
    ("org", "clause", "title", "action", "issue"),
    [
        ("绮栎书院", "在{org}脱产研修，身份为榛青班学员", "榛青班学员", "脱产研修", None),
        ("绮栎书院", "在{org}窑艺班培训，任研修学员", "研修学员", "培训", None),
        ("绮栎书院窑艺班", "在{org}学习，身份是学员", "学员", "学习", None),
        ("绮栎书院", "在{org}以学员身份集中进修", "学员", "集中进修", None),
        ("绮栎书院", "在{org}进修，为培训学员", "培训学员", "进修", None),
        ("绮栎书院", "在{org}后赴靛石学院窑艺班培训，任学员", "学员", "培训", "activity"),
        ("绮栎书院", "在{org}参访，同行者身份为榛青班学员", "学员", None, "activity"),
        ("绮栎书院", "同行者在{org}脱产研修，身份为学员", "学员", "研修", "activity"),
        ("绮栎书院", "在{org}集中进修；身份为学员", "学员", "进修", "activity"),
        ("绮栎书院", "在{org}学习，身份为学员。另有研修", "学员", "研修", "action"),
    ],
)
def test_evidence_for_explicit_training_identity(monkeypatch, org, clause, title, action, issue):
    source = f"{PERSON}，2013年2月至2016年8月{clause.format(org=org)}。"
    raw = response(
        prediction(org, title, source_quote=source, action=action, record_kind="training")
    )
    draft = Extraction.model_validate(raw)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(raw))
    extracted = evaluation.extract(local_settings(), source, MeteredPace(0))
    expected = [fact(org, title, kind="training")] if issue is None else []
    score = measure(material(expected, source), draft, extracted.draft, "{}")

    assert score.activities[0]["evidence_issues"] == ([issue] if issue else [])
    if issue:
        assert extracted.draft is None
    else:
        assert extracted.attempts == 1
        assert (score.split, score.dates) == (1, 2)
        assert evaluation.locate_activity(source, org, title, None, None) == evaluation.Activity(
            (source.index(org), source.index(org) + len(org)),
            (source.index(title), source.index(title) + len(title)),
        )


def test_unrelated_units_and_roles_in_one_quote_cannot_be_joined():
    other = "洛榆县水利局"
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长、兼任{other}局长。"
    case = material([fact(), fact(other, "局长")], source)
    draft = Extraction.model_validate(response(prediction(other, TITLE, source_quote=source)))
    result = measure(case, draft, draft, RuntimeSettings().rank_reference)
    assert result.activities[0]["status"] == "mispaired"
    assert result.evidence_mismatches == 1
    assert result.dates == result.split == result.groups == result.ranks == 0


def test_same_title_in_two_units_pairs_to_its_own_source_occurrence():
    other = "洛榆县水利局"
    first = f"2013年2月至2016年8月任{ORG}副局长"
    second = f"兼任{other}副局长"
    source = f"{PERSON}，{first}、{second}。"
    case = material([fact(), fact(other)], source)
    draft = Extraction.model_validate(
        response(
            prediction(other, source_quote=f"{first}、{second}"),
            prediction(source_quote=first),
        )
    )
    result = measure(case, draft, draft, RuntimeSettings().rank_reference)
    assert [item["expected"] for item in result.activities] == [1, 0]
    assert result.split == result.groups == result.ranks == 2


def test_retry_keeps_the_original_evidence_error_and_redacts_fabricated_text(monkeypatch):
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长、2018年7月任{ORG}局长。"
    case = material(
        [
            fact(),
            fact(
                title="局长",
                start="2018年7月",
                end=None,
                start_ym=201807,
                end_ym=None,
                group="b",
                rank=3,
            ),
        ],
        source,
    )
    bad = response(
        prediction(source_quote=source),
        prediction(title="局长", source_quote=source),
        prediction(title="合成敏感标记", source_quote=source),
    )
    good = response(
        prediction(source_quote=source),
        prediction(
            title="局长",
            start_text="2018年7月",
            end_text=None,
            source_quote=source,
        ),
    )
    replies = iter((bad, good))

    def send(_transport, request):
        assert "合成敏感标记" not in json.loads(request.content)["messages"][0]["content"]
        return transport(next(replies))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    report = evaluate([case], local_settings(), MeteredPace(0), "api")
    assert report["external_requests"] == 2
    assert report["correction_requests"] == 1
    assert report["first"]["hallucinated"] == 1
    assert report["first"]["evidence_mismatches"] == 1
    assert report["samples"][0]["first"]["activities"][1]["evidence_issues"] == ["dates"]
    assert report["final"]["dates"]["correct"] == 4
    assert "合成敏感标记" not in json.dumps(report, ensure_ascii=False)


def test_mention_of_a_colleague_is_not_an_appointment():
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长，与科室主任共同调研。"
    case = material([fact()], source)
    draft = Extraction.model_validate(
        response(
            prediction(source_quote=source),
            prediction(title="科室主任", start_text=None, end_text=None, source_quote=source),
        )
    )
    assert measure(case, draft, draft, RuntimeSettings().rank_reference).unsupported == 1


@pytest.mark.parametrize("connector", ["，与", "，并与", "，会同", "，同", "并与"])
def test_cropping_quote_cannot_turn_a_colleague_into_the_subject(monkeypatch, connector):
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长{connector}{ORG}科室主任共同调研。"
    case = material([fact()], source)
    fabricated = response(
        prediction(
            title="科室主任",
            start_text=None,
            end_text=None,
            source_quote=f"{ORG}科室主任",
        )
    )
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(fabricated))
    report = evaluate([case], local_settings(), MeteredPace(0), "offline")
    assert report["samples"][0]["final_state"] == "rejected"
    assert report["final"]["hallucinated"] == 1


def test_concurrent_role_only_inherits_the_shared_leading_dates(monkeypatch):
    other = "霁鹭县水利局"
    source = f"{PERSON}，2013年2月任{ORG}副局长，兼任{other}局长至2016年8月。"
    case = material([fact(end=None, end_ym=None), fact(other, "局长", rank=3)], source)
    first = response(
        prediction(source_quote=source), prediction(other, "局长", source_quote=source)
    )
    final = response(
        prediction(end_text=None, source_quote=source),
        prediction(other, "局长", source_quote=source),
    )
    replies = iter((first, final))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(next(replies)))
    report = evaluate([case], local_settings(), MeteredPace(0), "offline")
    assert report["correction_requests"] == 1
    assert report["samples"][0]["first"]["activities"][0]["evidence_issues"] == ["dates"]
    assert report["final"]["dates"]["correct"] == 4


def test_explicit_end_of_concurrent_role_overrides_shared_end(monkeypatch):
    other = "霁鹭县水利局"
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长，兼任{other}局长至2018年7月。"
    case = material([fact(), fact(other, "局长", end="2018年7月", end_ym=201807, rank=3)], source)
    raw = response(
        prediction(source_quote=source),
        prediction(other, "局长", source_quote=source, end_text="2018年7月"),
    )
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(raw))
    report = evaluate([case], local_settings(), MeteredPace(0), "offline")
    assert report["correction_requests"] == 0
    assert report["final"]["dates"]["correct"] == 4


@pytest.mark.parametrize(
    ("first_end", "connector", "second_end", "bad_role"),
    [
        ("至2016年8月", "兼任", "至今", 1),
        ("", "另任", "至2016年8月", 0),
    ],
)
def test_explicit_role_end_scope_never_falls_back_to_a_different_role(
    monkeypatch, first_end, connector, second_end, bad_role
):
    other = "霁鹭县水利局"
    source = f"{PERSON}，2013年2月{first_end}任{ORG}副局长，{connector}{other}局长{second_end}。"
    case = material([fact()], source)
    draft = response(
        prediction(source_quote=source), prediction(other, "局长", source_quote=source)
    )
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(draft))
    report = evaluate([case], local_settings(), MeteredPace(0), "offline")
    assert report["samples"][0]["final"]["activities"][bad_role]["evidence_issues"] == ["dates"]


def test_same_period_is_an_appointment_link_not_a_colleague_mention(monkeypatch):
    other = "霁鹭县水利局"
    source = f"{PERSON}，2013年2月至2016年8月任{ORG}副局长，同期任{other}局长。"
    case = material([fact(), fact(other, "局长", rank=3)], source)
    raw = response(prediction(source_quote=source), prediction(other, "局长", source_quote=source))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(raw))
    report = evaluate([case], local_settings(), MeteredPace(0), "offline")
    assert report["correction_requests"] == 0
    assert report["final"]["hallucinated"] == 0


def test_boundary_between_org_and_job_can_cut_through_the_role_prefix():
    case = material([fact()])
    draft = Extraction.model_validate(response(prediction(ORG + "副", "局长")))
    result = measure(case, draft, draft, RuntimeSettings().rank_reference)
    assert result.unsupported == result.missing == result.split == 0
    assert result.dates == 2


def test_generated_report_round_trips_normalization_without_exposing_unlocated_text(monkeypatch):
    case = material([fact()])
    raw = response(prediction(title=ORG + " " + TITLE))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: transport(raw))
    original = evaluate([case], local_settings(), MeteredPace(0), "offline")
    replay = evaluation.score_predictions(
        [case],
        local_settings(),
        "replay",
        original["predictions"],
        stop_reason=None,
        requests=0,
    )
    assert original["final"] == replay["final"]
    assert replay["samples"][0]["final_state"] == "accepted"
    assert ORG + " " + TITLE not in json.dumps(replay, ensure_ascii=False)


def test_replay_keeps_legacy_redacted_rows_visible_as_unverifiable():
    case = material([fact()])
    lost = response(prediction(title="〔未定位到原文〕"))
    replay = evaluation.score_predictions(
        [case],
        local_settings(),
        "replay",
        {case["id"]: {"first": lost, "final": lost, "accepted": True, "requests": 1}},
        stop_reason=None,
        requests=0,
    )
    assert replay["samples"][0]["final_state"] == "redacted_unverifiable"
    assert replay["predictions"][case["id"]]["accepted"] is True
    assert replay["final"]["unverifiable"] == 1
    assert replay["final"]["hallucinated"] == 0
    assert replay["final"]["dates"]["total"] == 2


@pytest.mark.parametrize("temporary", [f"挂职任{ORG}{TITLE}", f"到{ORG}挂职任{TITLE}"])
def test_temporary_post_cannot_borrow_grade_of_earlier_appointment_to_same_title(temporary):
    row = {
        "raw_org_name": ORG,
        "title": TITLE,
        "record_kind": "employment",
        "start_ym": 202005,
        "end_ym": None,
        "source_quote": f"2013年2月任{ORG}{TITLE}（正科级）；2020年5月{temporary}。",
    }
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference, action="挂职") == 0


def test_explicit_rank_matrix_survives_a_catalog_alias(tmp_path):
    catalog = tmp_path / "ingestion_organizations.json"
    catalog.write_text(
        json.dumps(
            {
                "organizations": [
                    {
                        "name": "陨杉县档案管理局",
                        "aliases": [ORG],
                        "admin_level": 3,
                        "node_type": "org",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    reference = evaluation.eval_reference(json.dumps({ORG: {TITLE: 4}}), catalog)
    row = {"raw_org_name": ORG, "title": TITLE, "record_kind": "employment"}
    assert rank_suggestion(row, None, reference) == 4
    assert rank_suggestion(row, None, reference, action="借调") == 0


def test_confirmed_institution_keeps_custom_inner_post_rank():
    org = "泠絮省财政厅"
    reference = json.loads(RuntimeSettings().rank_reference)
    reference["organizations"] = [{"name": org, "admin_level": 7, "node_type": "org"}]
    reference["positions"]["厅"]["other"]["省级"]["处长"] = 6
    row = {"raw_org_name": org, "title": "预算处处长", "record_kind": "employment"}
    assert rank_suggestion(row, None, json.dumps(reference)) == 6
