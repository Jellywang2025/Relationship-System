import json

import httpx
import pytest

from backend.ingestion import process_next

TASKS = "/api/ingestion/tasks"
MODEL = "https://model.example.test/v1"
RAW = "沈汐如，2014年至2016年任兰岫市委办联络科科长。2017年2月至2020年3月任兰岫市档案局副局长。"


def fixture_draft(text=RAW):
    return {
        "official": {"name": "沈汐如", "name_quote": "沈汐如"},
        "tenures": [
            {
                "raw_org_name": "兰岫市委办",
                "title": "联络科科长",
                "start_text": "2014年",
                "end_text": "2016年",
                "source_quote": text.split("。")[0] + "。",
            },
            {
                "raw_org_name": "兰岫市档案局",
                "title": "副局长",
                "start_text": "2017年2月",
                "end_text": "2020年3月",
                "source_quote": "2017年2月至2020年3月任兰岫市档案局副局长。",
            },
        ],
    }


def reply(draft):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "content": json.dumps(draft, ensure_ascii=False),
                    }
                }
            ]
        },
    )


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setenv("APP_INGESTION_INTERVAL_SECONDS", "0")
    seen = []
    handler = None

    def send(_transport, request):
        seen.append(request)
        assert handler is not None, "离线传输禁止实际外发"
        return handler(request)

    def install(callback):
        nonlocal handler
        handler = callback
        return seen

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    return install


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.is_success, response.text
    return response.json()


def details(client, task):
    response = client.get(TASKS + "/" + task["id"])
    assert response.is_success, response.text
    return response.json()


def setup_model(client):
    response = client.patch("/api/settings", json={"llm_base_url": MODEL, "llm_model": "offline"})
    assert response.is_success, response.text


def test_audit_preview_and_confirmed_tenures_use_the_same_derived_rank(instance, offline):
    source = "沈汐如。2019年1月至2020年12月任合成事务局局长、兼任合成协调处主任。"
    draft = {
        "official": {"name": "沈汐如", "name_quote": "沈汐如"},
        "tenures": [
            {
                "raw_org_name": org,
                "title": title,
                "start_text": "2019年1月",
                "end_text": "2020年12月",
                "source_quote": source.split("。", 1)[1],
                "is_concurrent": index == 1,
            }
            for index, (org, title) in enumerate((("合成事务局", "局长"), ("合成协调处", "主任")))
        ],
    }
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        reference = json.dumps({"合成事务局": {"局长": 7}, "合成协调处": {"主任": 4}})
        assert client.patch("/api/settings", json={"rank_reference": reference}).is_success
        task = post(client, TASKS, {"input_raw_text": source})
        assert process_next(client.app)
        ready = details(client, task)
        preview = ready["draft"]["tenures"]
        assert [row["rank_level"] for row in preview] == [7, 4]
        assert [row["group_preview"] for row in preview] == [
            {"rows": [0, 1], "max_rank_level": 7},
            {"rows": [0, 1], "max_rank_level": 7},
        ]
        result = post(
            client,
            TASKS + "/" + task["id"] + "/commit",
            {"revision": ready["revision"], "decision": "new"},
        )
        detail = client.get("/api/officials/" + result["official_id"]).json()
        assert detail["highest_rank_level"] == 7
        assert len(detail["tenure_groups"]) == 1
        assert detail["tenure_groups"][0]["max_rank_level"] == 7


@pytest.mark.parametrize("expected", [True, False])
def test_audit_rank_edit_updates_existing_tenure_and_checks_the_original_rank(
    instance, offline, expected
):
    offline(lambda _: reply(fixture_draft()))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        first = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        committed = post(
            client,
            TASKS + "/" + first["id"] + "/commit",
            {"revision": details(client, first)["revision"], "decision": "new"},
        )
        person = committed["official_id"]
        second = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        row = {
            "title": "联络科科长",
            "raw_org_name": "兰岫市委办",
            "start_ym": 2014,
            "end_ym": 2016,
            "rank_level": 4,
            "source_quote": RAW.split("。")[0] + "。",
        }
        body = {
            "revision": details(client, second)["revision"],
            "decision": "merge",
            "official_id": person,
            "tenures": [row],
        }
        endpoint = TASKS + "/" + second["id"] + "/commit"
        if expected:
            row["expected_rank_level"] = 3
            assert client.post(endpoint, json=body).status_code == 409
            row["expected_rank_level"] = 0
        else:
            row["confirm_rank_change"] = True
        assert post(client, endpoint, body)["status"] == "committed"
        profile = client.get("/api/officials/" + person).json()
        assert profile["highest_rank_level"] == 4
        assert next(row for row in profile["tenures"] if row["title"] == "联络科科长")[
            "is_manually_edited"
        ]


def test_audit_school_alias_refreshes_previous_alumni_relationship(instance, offline):
    offline(lambda _: reply(fixture_draft()))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        school = post(client, "/api/orgs", {"name": "合成大学", "node_type": "school"})["id"]
        left = post(
            client, "/api/officials", {"name": "校友甲", "education": [{"school": "兰岫市委办"}]}
        )["id"]
        right = post(
            client, "/api/officials", {"name": "校友乙", "education": [{"school": "合成大学"}]}
        )["id"]
        relations = f"/api/officials/{left}/relations"
        assert client.get(relations).json() == {"items": []}
        task = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        row = {
            "title": "联络科科长",
            "raw_org_name": "兰岫市委办",
            "record_kind": "employment",
            "start_ym": 2014,
            "end_ym": 2016,
            "org_node_id": school,
            "remember_alias": True,
            "source_quote": RAW.split("。")[0] + "。",
        }
        post(
            client,
            TASKS + "/" + task["id"] + "/commit",
            {"revision": details(client, task)["revision"], "decision": "new", "tenures": [row]},
        )
        (edge,) = client.get(relations).json()["items"]
        assert edge["matched_rules"] == ["BACKGROUND_LINK"]
        assert {edge["official_a_id"], edge["official_b_id"]} == {left, right}


@pytest.mark.parametrize("signal", [403, 412, 429, "redirect", "item-verification", "html"])
def test_baike_risk_transitions_to_paste_without_retry(instance, offline, signal):
    def handler(request):
        if request.url.host == "zh.wikipedia.org":
            assert request.url.params["variant"] == "zh-hans"
            return httpx.Response(200, json={"query": {"pages": [{"missing": True}]}})
        assert request.url.host == "baike.baidu.com"
        if signal == "redirect":
            return httpx.Response(302, headers={"Location": "https://wappass.baidu.com/verify"})
        if signal == "item-verification":
            return httpx.Response(302, headers={"Location": "/item/fixture?captcha=required"})
        if signal == "html":
            return httpx.Response(200, text="<title>百度百科安全验证</title>")
        return httpx.Response(signal)

    seen = offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        task = post(client, TASKS, {"input_name": "沈汐如"})
        assert process_next(client.app)
        result = details(client, task)
        assert result["status"] == "manual_paste_required"
        assert result["paste_url"].startswith("https://baike.baidu.com/item/")
        assert process_next(client.app) is False
    assert [request.url.host for request in seen] == ["zh.wikipedia.org", "baike.baidu.com"]


def test_interrupted_worker_resumes_same_task_on_restart(instance, offline):
    def interrupted(_):
        raise SystemExit

    seen = offline(interrupted)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        original = post(client, TASKS, {"input_raw_text": RAW})
        with pytest.raises(SystemExit):
            process_next(client.app)
        before = details(client, original)
        assert before["status"] == "extracting"
    offline(lambda _: reply(fixture_draft()))
    with instance.client() as client:
        assert instance.login(client).is_success
        assert process_next(client.app)
        after = details(client, original)
        assert after["status"] == "pending_review"
        assert after["source"] == before["source"]
        assert len(seen) == 2


def test_wikipedia_disambiguation_requires_selection_then_archives_q_code(instance, offline):
    title = "沈汐如（档案工作者）"
    other_title = "沈汐如（教育工作者）"

    def handler(request):
        if request.url.host == "model.example.test":
            return reply(fixture_draft())
        if request.url.params.get("action") == "parse":
            assert request.url.params["page"] == "沈汐如"
            return httpx.Response(
                200,
                json={
                    "parse": {
                        "text": f'<ul><li><a href="/wiki/{other_title}">教育</a></li>'
                        '<li><a class="new" href="/w/index.php">未建词条</a>'
                        '<a href="/wiki/附带地区">附带地区</a></li>'
                        '<li>只写人名，曾在<a href="/wiki/地名">地名</a>任职</li>'
                        f'<li><a href="/wiki/{title}">档案</a></li></ul>'
                    }
                },
            )
        if request.url.params.get("exintro"):
            assert request.url.params["titles"] == f"{other_title}|{title}"
            pages = [
                {"title": other_title, "extract": "1975年生，沄禾市教育工作者。"},
                {"title": title, "extract": "1971年生，兰岫市档案工作者。"},
            ]
        elif request.url.params["titles"] == title:
            pages = [{"title": title, "extract": RAW, "pageprops": {"wikibase_item": "Q4103162"}}]
        else:
            pages = [
                {
                    "title": "沈汐如",
                    "pageprops": {"disambiguation": ""},
                    "links": [{"title": title, "ns": 0}],
                }
            ]
        return httpx.Response(200, json={"query": {"pages": pages}})

    seen = offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        town = post(
            client,
            "/api/orgs",
            {
                "node_type": "region",
                "region_level": "city",
                "name": "兰岫市",
            },
        )
        post(client, "/api/officials", {"name": "沈汐如"})
        local = post(
            client,
            "/api/officials",
            {
                "name": "沈汐如",
                "hometown_region_id": town["id"],
                "birth_ym": 197108,
            },
        )
        task = post(client, TASKS, {"input_name": "沈汐如", "input_hint": "1971年"})
        assert process_next(client.app)
        choice = details(client, task)
        assert choice["status"] == "disambiguation_required"
        assert choice["disambiguation_candidates"][0]["summary"] == "1971年生，兰岫市档案工作者。"
        assert len(choice["disambiguation_candidates"]) == 2
        assert len(seen) == 3
        path = TASKS + "/" + task["id"] + "/select"
        assert (
            client.post(
                path,
                json={
                    "revision": choice["revision"],
                    "url": "https://zh.wikipedia.org/wiki/其他词条",
                },
            ).status_code
            == 422
        )
        post(
            client,
            path,
            {"revision": choice["revision"], "url": choice["disambiguation_candidates"][0]["url"]},
        )
        assert process_next(client.app)
        final = details(client, task)
        assert final["status"] == "pending_review"
        assert final["source"]["external_id"] == "Q4103162"
        assert final["source"]["raw_text"] == RAW
        assert final["draft"]["matches"][0]["id"] == local["id"]


def test_30_line_batch_deduplicates_and_resumes(instance, offline):
    raw_names = [f"林栖{letter}，兰岫" for letter in "甲乙丙丁戊己庚辛壬癸"]
    raw_names += [f"柯云{letter}，南芜" for letter in "甲乙丙丁戊己庚辛壬癸"]
    raw_names += raw_names[:8] + ["沈汐如，澄禾", "沈汐如，兰岫"]

    def handler(request):
        if request.url.host == "zh.wikipedia.org":
            title = request.url.params["titles"]
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": [
                            {
                                "title": title,
                                "extract": title + "。",
                                "pageprops": {},
                            }
                        ]
                    }
                },
            )
        payload = json.loads(request.content)
        name = payload["messages"][1]["content"].rstrip("。")
        return reply({"official": {"name": name, "name_quote": name}, "tenures": []})

    seen = offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        payload = {"names": "\n".join(raw_names)}
        assert len(post(client, "/api/ingestion/batches/preview", payload)["items"]) == 22
        batch = post(client, "/api/ingestion/batches", payload)
        for _ in range(3):
            assert process_next(client.app)
    with instance.client() as client:
        assert instance.login(client).is_success
        items = client.get(TASKS, params={"batch_id": batch["id"]}).json()
        assert items["counts"] == {"pending_review": 3, "queued": 19}
        while process_next(client.app):
            pass
        for task in batch["items"]:
            ready = details(client, task)
            assert ready["status"] == "pending_review"
            committed = post(
                client,
                TASKS + "/" + task["id"] + "/commit",
                {
                    "revision": ready["revision"],
                    "decision": "new",
                },
            )
            assert committed["status"] == "committed"
        counts = client.get(TASKS, params={"batch_id": batch["id"]}).json()["counts"]
        assert counts == {"committed": 22}
    assert len(seen) == 44


def test_review_guards_homonyms_and_preserves_private_layer(instance, offline):
    offline(lambda _: reply(fixture_draft()))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        person = post(client, "/api/officials", {"name": "沈汐如", "tags": ["继续核对"]})
        person_path = "/api/officials/" + person["id"]
        source = post(client, person_path + "/sources", {"raw_text": "私人留存的既有时间记录"})
        note = post(client, person_path + "/notes", {"content_md": "内部笔记"})
        other = post(client, "/api/officials", {"name": "云清晞"})
        relation = post(
            client,
            "/api/manual-relations",
            {
                "official_a_id": person["id"],
                "official_b_id": other["id"],
                "status": "confirmed",
                "note": "内部关系确认",
            },
        )
        org = post(client, "/api/orgs", {"name": "兰岫市委办公室", "node_type": "org"})
        task = post(client, TASKS, {"input_raw_text": RAW, "source_note": "市志卷三"})
        assert process_next(client.app)
        ready = details(client, task)
        draft = ready["draft"]
        assert [p["id"] for p in draft["matches"]] == [person["id"]]
        assert draft["tenures"][0]["date_warning"] == "有日期只精确到年份"
        assert draft["tenures"][0]["org_choices"] == [{"id": org["id"], "name": org["name"]}]
        path = TASKS + "/" + task["id"] + "/commit"
        assert client.post(path, json={"revision": ready["revision"]}).status_code == 409
        bad = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        # 客户端不能让任职使用另一条资料中的证据。
        bad_row = {"title": "副局长", "source_quote": "私人留存的既有时间记录"}
        denied = client.post(
            TASKS + "/" + bad["id"] + "/commit",
            json={
                "revision": details(client, bad)["revision"],
                "decision": "new",
                "tenures": [bad_row],
            },
        )
        assert denied.status_code == 422
        body = {
            "revision": ready["revision"],
            "decision": "merge",
            "official_id": person["id"],
            "tenures": [
                {
                    "title": "联络科科长",
                    "raw_org_name": "兰岫市委办",
                    "start_ym": 2014,
                    "end_ym": 2016,
                    "org_node_id": org["id"],
                    "remember_alias": True,
                    "source_quote": draft["tenures"][0]["source_quote"],
                },
                {
                    "title": "副局长",
                    "raw_org_name": "兰岫市档案局",
                    "start_ym": 201702,
                    "end_ym": 202003,
                    "source_quote": draft["tenures"][1]["source_quote"],
                },
            ],
        }
        committed = post(client, path, body)
        assert post(client, path, body) == committed
        profile = client.get(person_path).json()
        assert len(profile["tenures"]) == 2
        assert profile["tags"] == ["继续核对"]
        assert client.get(person_path + "/notes").json()["items"][0] == note
        assert client.get("/api/manual-relations").json()["items"][0] == relation
        ids = {row["id"] for row in client.get(person_path + "/sources").json()["items"]}
        assert ids == {source["id"], ready["source"]["id"]}
        assert client.get("/api/orgs/" + org["id"]).json()["aliases"] == ["兰岫市委办"]


def test_invalid_birth_date_requires_review_instead_of_crashing_commit(instance, offline):
    original = "沈汐如，1972年13月生。" + RAW
    draft = fixture_draft()
    draft["official"].update(birth_text="1972年13月", birth_quote="1972年13月生")
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": original})
        assert process_next(client.app)
        assert details(client, task)["draft"]["birth_warning"] is True


def test_upload_keeps_raw_markdown_and_local_source_note(instance, offline):
    def handler(request):
        assert request.url.host == "model.example.test"
        assert "私有出处备注" not in request.content.decode()
        assert "gov.cn" not in request.content.decode()
        return reply(fixture_draft())

    seen = offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        rejected = client.post(TASKS + "/upload", files={"file": ("data.html", RAW.encode())})
        assert rejected.status_code == 422
        result = client.post(
            TASKS + "/upload",
            data={
                "source_url": "https://example.gov.cn/record",
                "source_note": "私有出处备注",
            },
            files={"file": ("record.md", ("# 人物履历\r\n" + RAW).encode())},
        )
        assert result.status_code == 201
        assert process_next(client.app)
        saved = details(client, result.json())["source"]
        assert saved["raw_text"] == "# 人物履历\r\n" + RAW
        assert saved["source_type"] == "file_upload"
        assert saved["source_note"] == "私有出处备注"
    assert len(seen) == 1


def test_corrects_date_evidence_for_each_separate_promotion(instance, offline):
    raw = "沈汐如。2012年5月至2015年3月任云笙市财政局副局长，2015年4月至2019年6月升任云笙市财政局局长。"
    calls = []

    def handler(request):
        calls.append(request)
        return reply(
            {
                "official": {"name": "沈汐如", "name_quote": "沈汐如"},
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_text": "2012年5月" if len(calls) == 1 else "2015年4月",
                        "end_text": "2015年3月" if len(calls) == 1 else "2019年6月",
                    }
                ],
            }
        )

    offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        ready = details(client, task)
        assert ready["draft"]["tenures"][0]["start_ym"] == 201504
        assert len(calls) == 2
        denied = client.post(
            TASKS + "/" + task["id"] + "/commit",
            json={
                "revision": ready["revision"],
                "decision": "new",
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_ym": 201205,
                        "end_ym": 201503,
                    }
                ],
            },
        )
        assert denied.status_code == 422


def test_merge_canonicalizes_older_unbound_fact_without_duplicating_it(instance, offline):
    offline(lambda _: reply(fixture_draft()))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        target = post(client, "/api/officials", {"name": "沈汐如"})
        path = "/api/officials/" + target["id"]
        # 先从采集入库，形成早期未绑定标准机构的客观任职。
        first = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        initial = details(client, first)
        post(
            client,
            TASKS + "/" + first["id"] + "/commit",
            {
                "revision": initial["revision"],
                "official_id": target["id"],
                "decision": "merge",
            },
        )
        org = post(client, "/api/orgs", {"name": "兰岫市委办公室", "node_type": "org"})
        duplicate = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        ready = details(client, duplicate)
        row = {
            "title": "联络科科长",
            "raw_org_name": "兰岫市委办",
            "start_ym": 2014,
            "end_ym": 2016,
            "org_node_id": org["id"],
            "remember_alias": True,
            "source_quote": ready["draft"]["tenures"][0]["source_quote"],
        }
        post(
            client,
            TASKS + "/" + duplicate["id"] + "/commit",
            {
                "revision": ready["revision"],
                "official_id": target["id"],
                "decision": "merge",
                "tenures": [row],
            },
        )
        saved = client.get(path).json()["tenures"]
        assert len(saved) == 2
        assert [item["org_node_id"] for item in saved if item["title"] == "联络科科长"] == [
            org["id"]
        ]


def test_undated_reimport_preserves_confirmed_profile_and_one_fact(instance, offline):
    raw = "沈汐如，1972年2月生。现任兰岫市委办档案员。"
    offline(
        lambda _: reply(
            {
                "official": {
                    "name": "沈汐如",
                    "name_quote": "沈汐如",
                    "birth_text": "1972年2月",
                    "birth_quote": "1972年2月生",
                    "status": "active",
                    "status_quote": "现任兰岫市委办档案员",
                },
                "tenures": [
                    {
                        "raw_org_name": "兰岫市委办",
                        "title": "档案员",
                        "source_quote": "现任兰岫市委办档案员",
                    }
                ],
            }
        )
    )
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        target = post(
            client,
            "/api/officials",
            {
                "name": "沈汐如",
                "birth_ym": 197103,
                "current_status": "retired",
            },
        )
        for _ in range(2):
            task = post(client, TASKS, {"input_raw_text": raw})
            assert process_next(client.app)
            ready = details(client, task)
            post(
                client,
                TASKS + "/" + task["id"] + "/commit",
                {
                    "revision": ready["revision"],
                    "official_id": target["id"],
                    "decision": "merge",
                },
            )
        profile = client.get("/api/officials/" + target["id"]).json()
        assert len(profile["tenures"]) == 1
        assert profile["birth_ym"] == 197103
        assert profile["current_status"] == "retired"
        update = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        ready = details(client, update)
        path = TASKS + "/" + update["id"] + "/commit"
        body = {"revision": ready["revision"], "official_id": target["id"], "decision": "merge"}
        assert (
            client.post(
                path,
                json={
                    **body,
                    "expected_profile": {"current_status": "unknown"},
                },
            ).status_code
            == 409
        )
        post(client, path, {**body, "expected_profile": {"current_status": "retired"}})
        profile = client.get("/api/officials/" + target["id"]).json()
        assert profile["current_status"] == "active"
        assert profile["birth_ym"] == 197103
        assert len(profile["tenures"]) == 1


def test_review_preserves_a_standard_tenure_role(instance, offline):
    draft = fixture_draft()
    draft["tenures"][1]["role_type"] = "deputy_leader"
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        ready = details(client, task)
        assert ready["draft"]["tenures"][1]["role_type"] == "deputy_leader"
        result = post(
            client,
            TASKS + "/" + task["id"] + "/commit",
            {
                "revision": ready["revision"],
                "decision": "new",
            },
        )
        profile = client.get("/api/officials/" + result["official_id"]).json()
        assert profile["tenures"][0]["role_type"] == "deputy_leader"


def test_wikipedia_rate_limit_pauses_only_wiki_work_after_restart(instance, offline):
    def handler(request):
        if request.url.host == "zh.wikipedia.org":
            return httpx.Response(429, headers={"Retry-After": "120"})
        return reply(fixture_draft())

    seen = offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        first = post(client, TASKS, {"input_name": "沈汐如"})
        second = post(client, TASKS, {"input_name": "云清晞"})
        paste = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        assert details(client, first)["status"] == "failed"
    with instance.client() as client:
        assert instance.login(client).is_success
        assert process_next(client.app)
        assert not process_next(client.app)
        assert details(client, second)["status"] == "queued"
        assert details(client, paste)["status"] == "pending_review"
    assert [request.url.host for request in seen] == ["zh.wikipedia.org", "model.example.test"]


@pytest.mark.parametrize("transition", ["后任", "后来任"])
def test_successor_without_new_date_cannot_inherit_previous_roles_dates(
    instance, offline, transition
):
    raw = f"沈汐如。2012年5月至2015年3月任云笙市财政局副局长，{transition}云笙市财政局局长。"

    def handler(request):
        return reply(
            {
                "official": {"name": "沈汐如", "name_quote": "沈汐如"},
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_text": "2012年5月",
                        "end_text": "2015年3月",
                    }
                ],
            }
        )

    seen = offline(handler)
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        ready = details(client, task)
        assert ready["status"] == "failed"
        assert len(seen) == 2


@pytest.mark.parametrize("departure", ["", "，并于2015年3月卸任"])
@pytest.mark.parametrize("separator", ["，", ""])
def test_new_date_with_connective_stays_with_successor(instance, offline, separator, departure):
    raw = (
        f"沈汐如。2012年5月至2015年3月任云笙市财政局副局长{departure}"
        f"{separator}并于2016年升任云笙市财政局局长。"
    )
    seen = offline(
        lambda _: reply(
            {
                "official": {"name": "沈汐如", "name_quote": "沈汐如"},
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_text": "2016年",
                    }
                ],
            }
        )
    )
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        ready = details(client, task)
        assert ready["status"] == "pending_review"
        assert ready["draft"]["tenures"][0]["start_ym"] == 2016
        assert len(seen) == 1
        result = post(
            client,
            TASKS + "/" + task["id"] + "/commit",
            {
                "revision": ready["revision"],
                "decision": "new",
            },
        )
        profile = client.get("/api/officials/" + result["official_id"]).json()
        assert profile["tenures"][0]["raw_start_ym"] == 2016


@pytest.mark.parametrize(
    ("appointment", "departure"),
    [
        ("2012年5月", "，并于2015年3月卸任"),
        ("2012年5月", "并于2015年3月卸任"),
        ("2012年5月", "，于2015年3月离任"),
        ("2012年5月", "后于2015年3月被免去局长职务"),
        ("2012年5月", "（2015年3月15日卸任）"),
        ("2012年5月至2015年3月", "，并于2015年3月卸任"),
    ],
    ids=[
        "comma-resignation",
        "resignation",
        "departure",
        "removal",
        "exact-day",
        "repeated-end-date",
    ],
)
def test_explicit_departure_date_survives_extraction_and_review(
    instance, offline, appointment, departure
):
    raw = f"沈汐如。{appointment}任云笙市财政局局长{departure}。"
    seen = offline(
        lambda _: reply(
            {
                "official": {"name": "沈汐如", "name_quote": "沈汐如"},
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_text": "2012年5月",
                        "end_text": "2015年3月",
                    }
                ],
            }
        )
    )
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        ready = details(client, task)
        if appointment == "2012年5月" and departure in (
            "，并于2015年3月卸任",
            "（2015年3月15日卸任）",
        ):
            invalid = client.post(
                TASKS + "/" + task["id"] + "/commit",
                json={
                    "revision": ready["revision"],
                    "decision": "new",
                    "official": {"name": "沈汐如"},
                    "tenures": [
                        {
                            "raw_org_name": "云笙市财政局",
                            "title": "局长",
                            "source_quote": raw,
                            "start_ym": 201503,
                        }
                    ],
                },
            )
            assert invalid.status_code == 422
        response = client.post(
            TASKS + "/" + task["id"] + "/commit",
            json={
                "revision": ready["revision"],
                "decision": "new",
                "official": {"name": "沈汐如"},
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_ym": 201205,
                        "end_ym": 201503,
                    }
                ],
            },
        )
        assert (ready["status"], response.status_code) == ("pending_review", 200)
        assert ready["draft"]["tenures"][0]["end_ym"] == 201503
        assert len(seen) == 1
        profile = client.get("/api/officials/" + response.json()["official_id"]).json()
        (saved,) = profile["tenures"]
        assert (saved["start_ym"], saved["end_ym"], saved["source_quote"]) == (201205, 201503, raw)


@pytest.mark.parametrize("departure", ["，并于2015年3月卸任", "（2015年3月15日卸任）"])
def test_extraction_rejects_start_supported_only_by_departure(instance, offline, departure):
    raw = f"沈汐如。2012年5月任云笙市财政局局长{departure}。"
    seen = offline(
        lambda _: reply(
            {
                "official": {"name": "沈汐如", "name_quote": "沈汐如"},
                "tenures": [
                    {
                        "raw_org_name": "云笙市财政局",
                        "title": "局长",
                        "source_quote": raw,
                        "start_text": "2015年3月",
                    }
                ],
            }
        )
    )
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        assert details(client, task)["status"] == "failed"
        assert len(seen) == 2


def test_existing_principal_changes_only_when_explicitly_confirmed_and_present(instance, offline):
    raw = "沈汐如。2014年至2016年任兰岫市委办宋秋澜同志的秘书。"
    draft = {
        "official": {"name": "沈汐如", "name_quote": "沈汐如"},
        "tenures": [
            {
                "raw_org_name": "兰岫市委办",
                "title": "秘书",
                "source_quote": raw,
                "start_text": "2014年",
                "end_text": "2016年",
                "role_type": "secretary",
            }
        ],
    }
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        row = {
            "raw_org_name": "兰岫市委办",
            "title": "秘书",
            "source_quote": raw,
            "start_ym": 2014,
            "end_ym": 2016,
            "role_type": "secretary",
        }
        task = post(client, TASKS, {"input_raw_text": raw})
        assert process_next(client.app)
        result = post(
            client,
            TASKS + "/" + task["id"] + "/commit",
            {
                "revision": details(client, task)["revision"],
                "decision": "new",
                "tenures": [{**row, "explicit_principal_name": "宋秋澜"}],
            },
        )
        official_id = result["official_id"]
        current = "/api/officials/" + official_id
        omitted = {}
        cleared = {"explicit_principal_name": None}
        for submitted, changed, expected in [
            (omitted, cleared, "宋秋澜"),
            (cleared, omitted, None),
        ]:
            followup = post(client, TASKS, {"input_raw_text": raw})
            assert process_next(client.app)
            path = TASKS + "/" + followup["id"] + "/commit"
            body = {
                "revision": details(client, followup)["revision"],
                "decision": "merge",
                "official_id": official_id,
                "tenures": [{**row, **submitted, "confirm_role_change": True}],
            }
            receipt = post(client, path, body)
            facts = client.get(current).json()
            assert facts["tenures"][0]["explicit_principal_name"] == expected
            assert post(client, path, body) == receipt

            changed_principal = {
                **body,
                "tenures": [{**row, **changed, "confirm_role_change": True}],
            }
            assert client.post(path, json=changed_principal).status_code == 409
            assert client.post(path, json={**body, "expected_profile": None}).status_code == 409
            assert client.get(current).json() == facts
            assert details(client, followup)["revision"] == receipt["revision"]


def test_bound_organization_and_existing_role_require_an_explicit_choice(instance, offline):
    text = "沈汐如。2014年起任兰岫市委办副主任。"
    draft = {
        "official": {"name": "沈汐如", "name_quote": "沈汐如"},
        "tenures": [
            {
                "raw_org_name": "兰岫市委办",
                "title": "副主任",
                "source_quote": text,
                "start_text": "2014年",
            }
        ],
    }
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        org = post(client, "/api/orgs", {"name": "兰岫市委办公室", "node_type": "org"})
        first = post(client, TASKS, {"input_raw_text": text})
        assert process_next(client.app)
        ready = details(client, first)
        row = {
            "raw_org_name": "兰岫市委办",
            "title": "副主任",
            "source_quote": text,
            "start_ym": 2014,
            "org_node_id": org["id"],
        }
        saved = post(
            client,
            TASKS + "/" + first["id"] + "/commit",
            {
                "revision": ready["revision"],
                "decision": "new",
                "tenures": [row],
            },
        )
        closing = "沈汐如。2014年至2020年任兰岫市委办副主任。"
        draft["tenures"][0].update(source_quote=closing, end_text="2020年")
        later = post(client, TASKS, {"input_raw_text": closing})
        assert process_next(client.app)
        ready = details(client, later)
        path = TASKS + "/" + later["id"] + "/commit"
        body = {
            "revision": ready["revision"],
            "decision": "merge",
            "official_id": saved["official_id"],
        }
        assert (
            client.post(
                path,
                json={
                    **body,
                    "tenures": [
                        {**row, "org_node_id": None, "source_quote": closing, "end_ym": 2020}
                    ],
                },
            ).status_code
            == 409
        )
        fixed = {**row, "source_quote": closing, "end_ym": 2020, "role_type": "deputy_leader"}
        post(client, path, {**body, "tenures": [{**fixed, "confirm_role_change": True}]})
        profile_path = "/api/officials/" + saved["official_id"]
        assert client.get(profile_path).json()["tenures"][0]["role_type"] == "deputy_leader"
        next_task = post(client, TASKS, {"input_raw_text": closing})
        assert process_next(client.app)
        ready = details(client, next_task)
        post(
            client,
            TASKS + "/" + next_task["id"] + "/commit",
            {
                **body,
                "revision": ready["revision"],
                "tenures": [{**fixed, "role_type": "hub_staff", "confirm_role_change": True}],
            },
        )
        profile = client.get(profile_path).json()
        assert len(profile["tenures"]) == 1
        assert profile["tenures"][0]["role_type"] == "hub_staff"


def test_retry_after_creating_a_standard_organization_returns_same_receipt(instance, offline):
    offline(lambda _: reply(fixture_draft()))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        region = post(
            client,
            "/api/orgs",
            {
                "name": "兰岫市",
                "node_type": "region",
                "region_level": "city",
            },
        )
        task = post(client, TASKS, {"input_raw_text": RAW})
        assert process_next(client.app)
        ready = details(client, task)
        body = {
            "revision": ready["revision"],
            "decision": "new",
            "tenures": [
                {
                    "title": "联络科科长",
                    "raw_org_name": "兰岫市委办",
                    "start_ym": 2014,
                    "end_ym": 2016,
                    "source_quote": ready["draft"]["tenures"][0]["source_quote"],
                    "new_org": {
                        "name": "兰岫市委办公室",
                        "node_type": "org",
                        "region_id": region["id"],
                    },
                    "remember_alias": True,
                }
            ],
        }
        path = TASKS + "/" + task["id"] + "/commit"
        receipt = post(client, path, body)
        assert post(client, path, body) == receipt
        orgs = client.get("/api/orgs").json()["items"]
        assert sum(org["name"] == "兰岫市委办公室" for org in orgs) == 1
