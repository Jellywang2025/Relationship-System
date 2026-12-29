from contextlib import closing

import pytest
from fastapi import HTTPException


def post(client, path, **data):
    response = client.post(f"/api{path}", json=data)
    assert response.status_code == 201, response.text
    return response.json()


def test_merge_rebinds_references_and_retains_names(instance):
    with instance.client() as client:
        assert client.get("/api/orgs").status_code == 401
        assert instance.login(client).status_code == 200
        target = post(client, "/orgs", name="演练办公厅", node_type="org")
        duplicate = post(client, "/orgs", name="演练办", node_type="org", aliases=["演办"])
        child = post(
            client, "/orgs", name="演练下属部门", node_type="org", parent_id=duplicate["id"]
        )
        official = post(client, "/officials", name="合成甲")
        post(
            client,
            f"/officials/{official['id']}/tenures",
            title="演练职务",
            raw_org_name="演练办",
            org_node_id=duplicate["id"],
            start_ym=201501,
            end_ym=201801,
        )
        blocked = client.post(f"/api/orgs/{duplicate['id']}/merge", json={"target_id": child["id"]})
        assert blocked.status_code == 409
        result = client.post(f"/api/orgs/{duplicate['id']}/merge", json={"target_id": target["id"]})
        assert result.status_code == 200
        assert set(result.json()["aliases"]) == {"演练办", "演办"}
        assert client.get(f"/api/orgs/{duplicate['id']}").status_code == 404
        assert client.get(f"/api/orgs/{child['id']}").json()["parent_id"] == target["id"]
        tenure = client.get(f"/api/officials/{official['id']}").json()["tenures"][0]
        assert (tenure["org_node_id"], tenure["raw_org_name"]) == (target["id"], "演练办")


def test_timeline_distinguishes_unknown_and_current_and_unions_concurrent_months(instance):
    with instance.client() as client:
        assert instance.login(client).status_code == 200
        city = post(client, "/orgs", name="沙盘市", node_type="region", region_level="city")
        office = post(client, "/orgs", name="沙盘局", node_type="org", region_id=city["id"])
        a = post(client, "/officials", name="合成甲")
        b = post(client, "/officials", name="合成乙")
        for title, dates in (
            ("局长", {"start_ym": 2015, "end_ym": 2016, "date_precision": "year"}),
            ("兼任", {"start_ym": 201603, "end_ym": 201701}),
            ("未知", {"start_ym": 201701}),
        ):
            post(
                client,
                f"/officials/{a['id']}/tenures",
                title=title,
                org_node_id=office["id"],
                **dates,
            )
        post(
            client,
            f"/officials/{b['id']}/tenures",
            title="处长",
            org_node_id=office["id"],
            start_ym=201701,
            is_current=True,
        )
        params = {"org_id": city["id"], "start_ym": 201507, "end_ym": 201702}
        assert client.get("/api/timeline", params=params).json() == {"items": []}
        result = client.get("/api/timeline", params={**params, "include_descendants": "true"})
        assert result.status_code == 200
        items = {item["official_id"]: item for item in result.json()["items"]}
        assert {key: val["overlap_months"] for key, val in items.items()} == {
            a["id"]: 19,
            b["id"]: 2,
        }
        assert {row["title"] for row in items[a["id"]]["tenures"]} == {"局长", "兼任"}
        exact = client.get("/api/timeline", params={**params, "org_id": office["id"]})
        assert exact.status_code == 200
        assert exact.json()["items"] == result.json()["items"]


def test_search_combines_pinyin_private_text_org_alias_and_filters(instance):
    with instance.client() as client:
        assert instance.login(client).status_code == 200
        org = post(client, "/orgs", name="沙盘资料室", node_type="org", aliases=["沙资室"])
        a = post(
            client,
            "/officials",
            name="合成甲",
            aliases=["仿真甲"],
            tags=["样本"],
            topics=["专题西"],
            current_status="active",
            family_notes="备忘符号%_",
        )
        path = f"/officials/{a['id']}"
        post(client, f"{path}/tenures", title="资料员", org_node_id=org["id"], rank_level=4)
        post(client, f"{path}/notes", content_md="笔记墨迹")
        post(client, "/officials", name="合成乙", current_status="retired", tags=["样本"])
        for term in ("he cheng jia", "fangzhenjia", "沙资室", "资料员", "笔记墨迹", "%_"):
            response = client.get(
                "/api/search",
                params={
                    "q": term,
                    "tag": "样本",
                    "topic": "专题西",
                    "min_rank": 4,
                    "status": "active",
                },
            )
            assert response.status_code == 200
            assert [row["id"] for row in response.json()["items"]] == [a["id"]]
        assert client.get("/api/search", params={"tag": "样"}).json() == {"items": []}


def test_review_increment_keeps_private_state_and_retries_identified_tenure(instance):
    from backend.records import apply_facts

    with instance.client() as client:
        assert instance.login(client).status_code == 200
        a = post(client, "/officials", name="沙盘人物甲", tags=["内部"])
        b = post(client, "/officials", name="沙盘人物乙")
        path = f"/officials/{a['id']}"
        entry = post(client, f"{path}/tenures", title="人工维护", rank_level=6)
        group = post(client, f"{path}/tenure-groups", tenure_ids=[entry["id"]], rank_override=7)
        post(client, f"{path}/notes", content_md="人工核对记录")
        relation = post(
            client,
            "/manual-relations",
            official_a_id=b["id"],
            official_b_id=a["id"],
            direction="a_to_b",
            status="excluded",
        )
        assert relation["official_a_id"] < relation["official_b_id"]
        assert relation["direction"] == (
            "a_to_b" if relation["official_a_id"] == b["id"] else "b_to_a"
        )
        tenure_id = "ffb29beb-67d5-4204-bce4-7f85d54f327d"
        data = {
            "official": {
                "current_title": "审核追加",
                "aliases": ["\ufeff审核、曾用名\n  组", "审核、曾用名 组", " "],
                "tags": ["覆盖失败"],
                "family_notes": "不可写入",
            },
            "tenures": [{"id": tenure_id, "title": "审核任职", "rank_level": 5}],
        }
        db = client.app.state.database
        for _ in range(2):
            with db.write() as conn:
                assert apply_facts(conn, official_id=a["id"], facts=data) == a["id"]
        with pytest.raises(HTTPException, match="人工修订"), db.write() as conn:
            apply_facts(
                conn,
                official_id=a["id"],
                facts={
                    "official": {"name": "不应落库"},
                    "tenures": [{"id": entry["id"], "title": "不应覆盖"}],
                },
            )
        actual = client.get(f"/api{path}").json()
        assert actual["name"] == "沙盘人物甲"
        assert actual["current_title"] == "审核追加"
        assert actual["aliases"] == ["审核、曾用名 组"]
        assert actual["family_notes"] is None
        assert actual["tags"] == ["内部"]
        assert actual["highest_rank_level"] == 7
        assert actual["tenure_groups"][0]["id"] == group["id"]
        assert {row["title"] for row in actual["tenures"]} == {"人工维护", "审核任职"}
        assert len(actual["tenures"]) == 2
        assert client.get(f"/api{path}/notes").json()["items"][0]["content_md"] == "人工核对记录"
        restored = client.patch(
            f"/api/manual-relations/{relation['id']}", json={"status": "confirmed"}
        )
        assert restored.json()["status"] == "confirmed"


def test_archive_and_private_data_restore_and_previous_schema_migrates(instance, tmp_path):
    from backend import auth, settings
    from backend.db import migrate

    with instance.client() as client:
        assert instance.login(client).status_code == 200
        person = post(client, "/officials", name="备份演练人物", business_notes="私有备忘")
        path = f"/officials/{person['id']}"
        source = post(
            client, f"{path}/sources", raw_text="  合成原文\n第二行\n", source_note="演练"
        )
        old = post(
            client,
            f"{path}/tenures",
            title="任职演练",
            source_doc_id=source["id"],
            start_ym=201500,
            end_ym=201612,
            start_precision="year",
            end_precision="month",
        )
        assert old["start_ym"] == 201501
        assert old["raw_start_ym"] == 201500
        assert old["end_precision"] == "month"
        assert client.patch(
            f"/api{path}/sources/{source['id']}", json={"raw_text": "替换"}
        ).status_code in {404, 405}
        note = post(client, f"{path}/notes", content_md="    备份私记\n")
        for topic in ("已确认", "待讨论", "待讨论"):
            assert client.post(f"/api{path}/topics", json={"topic": topic}).status_code == 200
        snapshot = client.get("/api/backup").content
        assert client.delete(f"/api{path}").status_code == 204
        response = client.post(
            "/api/backup/restore",
            files={"file": ("snapshot.sqlite", snapshot)},
            data={"confirm": "true"},
        )
        assert response.is_success, response.text
        assert instance.login(client).is_success
        profile = client.get(f"/api{path}").json()
        assert profile["business_notes"] == "私有备忘"
        assert profile["topics"] == ["已确认", "待讨论"]
        assert profile["tenures"][0]["source_doc_id"] == source["id"]
        assert client.get(f"/api{path}/notes/{note['id']}").json()["content_md"] == "    备份私记\n"
        assert (
            client.get(f"/api{path}/sources").json()["items"][0]["raw_text"]
            == "  合成原文\n第二行\n"
        )

        previous = tmp_path / "v2.sqlite"
        with closing(client.app.state.database.connect(previous)) as conn:
            migrate(conn, initialize=True, target=2)
            auth.initialize_admin(conn, client.app.state.config)
            settings.initialize_settings(conn)
        assert client.post(
            "/api/backup/restore",
            files={"file": ("v2.sqlite", previous.read_bytes())},
            data={"confirm": "true"},
        ).is_success
        assert instance.login(client).is_success
        assert client.get("/api/officials").json() == {"items": []}
        post(client, "/officials", name="迁移后档案")


def test_public_patch_checks_explicit_research_precondition(instance):
    with instance.client() as client:
        assert instance.login(client).is_success
        person = client.post(
            "/api/officials",
            json={"name": "合成人物", "current_title": "旧职务", "tags": ["当前标签"]},
        ).json()
        path = "/api/officials/" + person["id"]
        data = {"current_title": "新职务", "expected_research": {"tags": ["旧标签"]}}
        response = client.patch(path, json=data)
        assert (response.status_code, client.get(path).json()["current_title"]) == (409, "旧职务")
        data["expected_research"] = {"tags": ["当前标签"], "topics": None}
        accepted = client.patch(path, json=data)
        assert accepted.is_success
        assert accepted.json()["current_title"] == "新职务"


def test_research_rejects_stale_topic_replacement_without_touching_other_fields(instance):
    with instance.client() as client:
        assert instance.login(client).is_success
        person = post(client, "/officials", name="专题演练", topics=["旧专题"])
        path = f"/api/officials/{person['id']}"
        assert client.post(path + "/topics", json={"topic": "后来加入"}).is_success
        result = client.patch(
            path,
            json={
                "topics": ["另一专题"],
                "family_notes": "不应落库",
                "expected_research": {"topics": ["旧专题"]},
            },
        )
        assert result.status_code == 409, result.text
        saved = client.patch(path, json={"family_notes": "独立修改"}).json()
        assert saved["topics"] == ["旧专题", "后来加入"]
        assert saved["family_notes"] == "独立修改"
        updated = client.patch(
            path,
            json={
                "topics": ["已复核"],
                "expected_research": {"topics": saved["topics"]},
            },
        )
        assert updated.status_code == 200
        assert updated.json()["topics"] == ["已复核"]
        stale_memo = client.patch(
            path,
            json={
                "family_notes": "迟到修改",
                "expected_research": {"family_notes": "旧版家族备注"},
            },
        )
        assert stale_memo.status_code == 409
        assert client.get(path).json()["family_notes"] == "独立修改"
        duplicate = client.patch(path, json={"tags": ["重复标签", " 重复标签 "]})
        assert duplicate.json()["tags"] == ["重复标签"]


def test_reviewed_quote_follows_its_new_archived_source(instance):
    from backend.records import apply_facts

    with instance.client() as client:
        assert instance.login(client).is_success
        person = post(client, "/officials", name="来源演练")
        path = f"/officials/{person['id']}"
        older = post(client, f"{path}/sources", raw_text="第一份资料记载甲职务。")
        newer = post(client, f"{path}/sources", raw_text="第二份资料记载乙职务。")
        db = client.app.state.database
        with db.write() as conn:
            apply_facts(
                conn,
                official_id=person["id"],
                facts={
                    "source_doc_id": older["id"],
                    "tenures": [{"title": "演练职务", "source_quote": "甲职务"}],
                },
            )
        old = client.get(f"/api{path}/tenures").json()["items"][0]
        with db.write() as conn:
            apply_facts(
                conn,
                official_id=person["id"],
                facts={
                    "source_doc_id": newer["id"],
                    "tenures": [{"id": old["id"], "source_quote": "乙职务"}],
                },
            )
        revised = client.get(f"/api{path}/tenures/{old['id']}").json()
        assert revised["source_doc_id"] == newer["id"]
        assert revised["source_quote"] == "乙职务"
        with pytest.raises(HTTPException, match="原文摘录"), db.write() as conn:
            apply_facts(
                conn,
                official_id=person["id"],
                facts={
                    "source_doc_id": older["id"],
                    "tenures": [{"id": old["id"], "source_quote": "不存在的摘录"}],
                },
            )
        assert client.get(f"/api{path}/tenures/{old['id']}").json() == revised


def test_training_rank_does_not_change_employment_group_or_search_rank(instance):
    with instance.client() as client:
        assert instance.login(client).is_success
        person = post(client, "/officials", name="计级演练")
        path = f"/officials/{person['id']}"
        job = post(client, f"{path}/tenures", title="工作经历", rank_level=4)
        study = post(
            client, f"{path}/tenures", title="培训经历", record_kind="training", rank_level=8
        )
        group = post(client, f"{path}/tenure-groups", tenure_ids=[job["id"], study["id"]])
        assert group["max_rank_level"] == 4
        assert client.get(f"/api{path}").json()["highest_rank_level"] == 4
        assert client.get("/api/search", params={"min_rank": 8}).json() == {"items": []}
        result = client.patch(f"/api{path}/tenure-groups/{group['id']}", json={"rank_override": 7})
        assert result.json()["max_rank_level"] == 7
        assert client.get(f"/api{path}").json()["highest_rank_level"] == 7
        assert (
            client.get("/api/search", params={"min_rank": 7}).json()["items"][0]["id"]
            == person["id"]
        )


def test_merge_rejects_alias_overflow_atomically(instance):
    with instance.client() as client:
        assert instance.login(client).is_success
        keep = post(
            client,
            "/orgs",
            name="保留机构",
            node_type="org",
            aliases=[f"别名{n}" for n in range(100)],
        )
        source = post(client, "/orgs", name="超限来源", node_type="org", aliases=["来源别名"])
        response = client.post(f"/api/orgs/{source['id']}/merge", json={"target_id": keep["id"]})
        assert response.status_code == 409
        assert client.get(f"/api/orgs/{source['id']}").json() == source
        assert client.get(f"/api/orgs/{keep['id']}").json() == keep


def test_short_names_normalize_across_write_read_and_search(instance):
    import json

    with instance.client() as client:
        assert instance.login(client).is_success
        raw = "\ufeff  档案、甲\r\n  二组\x00 "
        canonical = "档案、甲 二组"
        org = post(
            client, "/orgs", name="规范演练机构", node_type="org", aliases=[raw, canonical, " \t"]
        )
        person = post(
            client,
            "/officials",
            name="短名称演练",
            aliases=[raw, canonical],
            tags=[raw, " \t", canonical],
            topics=[raw, canonical],
            family_notes="  正文\n\n  ",
        )
        assert (
            org["aliases"] == person["aliases"] == person["tags"] == person["topics"] == [canonical]
        )
        assert person["family_notes"] == "  正文\n\n  "
        path = f"/api/officials/{person['id']}"
        with client.app.state.database.write() as conn:
            conn.execute(
                "UPDATE official_research SET topics_json=? WHERE official_id=?",
                (json.dumps([raw, canonical, " "]), person["id"]),
            )
            conn.execute(
                "UPDATE org_aliases SET alias_name=? WHERE org_node_id=?", (raw, org["id"])
            )
        assert client.get(path).json()["topics"] == [canonical]
        assert client.get("/api/orgs").json()["items"][0]["aliases"] == [canonical]
        for params in ({"topic": raw}, {"tag": raw}, {"q": raw}):
            assert [
                item["id"] for item in client.get("/api/search", params=params).json()["items"]
            ] == [person["id"]]
        post(client, f"/officials/{person['id']}/tenures", title="异名任职", org_node_id=org["id"])
        assert (
            client.get("/api/search", params={"q": "甲 二"}).json()["items"][0]["id"]
            == person["id"]
        )
        result = client.post(path + "/topics", json={"topic": "\ufeff追加\r\n专题"})
        assert (
            result.json()["topics"] == client.get(path).json()["topics"] == [canonical, "追加 专题"]
        )
        with client.app.state.database.read() as conn:
            stored = conn.execute(
                "SELECT topics_json FROM official_research WHERE official_id=?", (person["id"],)
            ).fetchone()[0]
            assert json.loads(stored) == [canonical, "追加 专题"]


def test_record_patch_checks_fields_atomically_and_ignores_legacy_null_lists(instance):
    with instance.client() as client:
        assert instance.login(client).is_success
        person = post(client, "/officials", name="前置条件演练", aliases=["原名"])
        org = post(client, "/orgs", name="前置条件机构", node_type="org", aliases=["原名"])
        for base, item in (("officials", person), ("orgs", org)):
            path = f"/api/{base}/{item['id']}"
            key, old = ("current_title", None) if base == "officials" else ("admin_level", 0)
            current = "新职务" if base == "officials" else 4
            assert client.patch(path, json={"aliases": ["另一端"]}).is_success
            response = client.patch(path, json={key: current, "expected": {key: old}})
            assert response.is_success and response.json()["aliases"] == ["另一端"]
            conflict = client.patch(
                path,
                json={
                    "aliases": ["旧端写入"],
                    key: old,
                    "expected": {"aliases": ["原名"], key: current},
                },
            )
            assert conflict.status_code == 409
            saved = client.get(path).json()
            assert saved[key] == current and saved["aliases"] == ["另一端"]
        path = f"/api/officials/{person['id']}"
        response = client.patch(
            path,
            json={
                "tags": ["新标签", "  "],
                "family_notes": "  原样\n\n  ",
                "expected_research": {"tags": None, "topics": None, "family_notes": None},
            },
        )
        assert response.is_success
        assert response.json()["tags"] == ["新标签"]
        assert response.json()["family_notes"] == "  原样\n\n  "
