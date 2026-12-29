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

    def handler(request):
        if request.url.host == "model.example.test":
            return reply(fixture_draft())
        if request.url.params.get("exintro"):
            pages = [{"title": title, "extract": "兰岫市档案工作者。"}]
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
        task = post(client, TASKS, {"input_name": "沈汐如", "input_hint": "兰岫"})
        assert process_next(client.app)
        choice = details(client, task)
        assert choice["status"] == "disambiguation_required"
        assert choice["disambiguation_candidates"][0]["summary"] == "兰岫市档案工作者。"
        assert len(seen) == 2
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
