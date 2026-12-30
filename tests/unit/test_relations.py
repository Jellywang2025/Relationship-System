from hashlib import sha256

import pytest

from backend.relations_rules import POLICY


def post(client, path, **payload):
    response = client.post("/api" + path, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def read(client, path, **params):
    response = client.get("/api" + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def add_tenure(client, person, title, start, end, **fields):
    return post(
        client, f"/officials/{person}/tenures", title=title, start_ym=start, end_ym=end, **fields
    )


@pytest.mark.parametrize("immediate_params", [{}, {"skip_recompute": "false"}])
def test_deferred_tenures_match_immediate_recompute(instance, immediate_params):
    with instance.client() as client:
        rebuild = "/api/relations/recompute"
        assert client.post(rebuild).status_code == 401
        instance.login(client)
        assert client.post(rebuild, headers={"Origin": "https://other.test"}).status_code == 403

        def write_pair(label, params):
            office = post(client, "/orgs", name=f"合成机构{label}", node_type="org")["id"]
            people = []
            for role in ("甲", "乙"):
                person = post(client, "/officials", name=f"合成档案{label}{role}")["id"]
                path = f"/officials/{person}"
                tenure = client.post(
                    "/api" + path + "/tenures",
                    params=params,
                    json={
                        "title": "馆员",
                        "org_node_id": office,
                        "rank_level": 4,
                        "start_ym": 2020,
                        "end_ym": 2020,
                    },
                )
                assert tenure.status_code == 201, tenure.text
                saved = read(client, path)
                (stored,) = saved["tenures"]
                assert stored["id"] == tenure.json()["id"]
                assert (stored["start_ym"], stored["end_ym"]) == (202001, 202012)
                assert saved["highest_rank_level"] == 4
                people.append(person)
            return people

        def edges(people):
            return read(client, f"/officials/{people[0]}/relations")["items"]

        immediate = write_pair("即时", immediate_params)
        (reference,) = edges(immediate)
        deferred = write_pair("延迟", {"skip_recompute": "true"})
        assert edges(deferred) == []
        assert client.post(rebuild).status_code == 204
        (rebuilt,) = edges(deferred)
        assert {rebuilt["official_a_id"], rebuilt["official_b_id"]} == set(deferred)
        for field in ("tier", "composite_score", "matched_rules"):
            assert rebuilt[field] == reference[field]
        assert edges(immediate) == [reference]


def test_deferred_profile_and_school_writes_wait_for_recompute(instance):
    with instance.client() as client:
        instance.login(client)
        defer = {"skip_recompute": "true"}

        def education(school):
            return [{"school": school, "start_year": 2001, "end_year": 2005}]

        def assert_no_edges(person):
            assert read(client, f"/officials/{person}/relations")["items"] == []

        first = post(client, "/officials", name="合成甲", education=education("合成学堂"))["id"]
        second = post(client, "/officials", name="合成乙", education=education("合成旧学堂"))["id"]
        school = client.post(
            "/api/orgs",
            params=defer,
            json={"name": "合成学堂", "node_type": "school", "aliases": ["合成旧学堂"]},
        )
        assert school.status_code == 201
        assert_no_edges(first)

        school_path = "/api/orgs/" + school.json()["id"]
        aliases = ["合成旧学堂", "合成别称"]
        assert client.patch(school_path, params=defer, json={"aliases": aliases}).status_code == 200
        assert set(client.get(school_path).json()["aliases"]) == set(aliases)
        assert_no_edges(first)

        third = client.post(
            "/api/officials",
            params=defer,
            json={"name": "合成丙", "education": education("合成别称")},
        )
        assert third.status_code == 201
        third_id = third.json()["id"]
        assert_no_edges(third_id)

        fourth = post(client, "/officials", name="合成丁")["id"]
        updated = client.patch(
            f"/api/officials/{fourth}", params=defer, json={"education": education("合成学堂")}
        )
        assert updated.status_code == 200
        assert read(client, f"/officials/{fourth}")["education"][0]["school"] == "合成学堂"
        assert_no_edges(fourth)

        assert client.post("/api/relations/recompute").status_code == 204
        edges = read(client, f"/officials/{first}/relations")["items"]
        assert {frozenset((edge["official_a_id"], edge["official_b_id"])) for edge in edges} == {
            frozenset((first, other)) for other in (second, third_id, fourth)
        }
        assert {edge["composite_score"] for edge in edges} == {35}


def test_deferred_tenures_preserve_region_reference_validation(instance):
    with instance.client() as client:
        instance.login(client)
        region = post(client, "/orgs", name="合成市", node_type="region", region_level="city")["id"]
        person = post(client, "/officials", name="合成档案")["id"]
        for title in ("演练主职", "演练兼任"):
            result = client.post(
                f"/api/officials/{person}/tenures",
                params={"skip_recompute": "true"},
                json={"org_node_id": region, "title": title, "start_ym": 202001, "end_ym": 202012},
            )
            assert result.status_code == 201
        result = client.patch(
            f"/api/orgs/{region}", json={"node_type": "org", "region_level": None}
        )
        assert result.status_code == 409
        assert read(client, f"/orgs/{region}")["node_type"] == "region"

        other = post(client, "/orgs", name="合成乙市", node_type="region", region_level="city")[
            "id"
        ]
        moved = client.patch(
            f"/api/orgs/{region}", params={"skip_recompute": "true"}, json={"region_id": other}
        )
        assert moved.status_code == 200
        (group,) = read(client, f"/officials/{person}")["tenure_groups"]
        assert group["primary_region_id"] == other


def test_home_summary_counts_derived_pairs_with_overrides_and_stable_limit(instance):
    with instance.client() as client:
        assert client.get("/api/relations/summary").status_code == 401
        instance.login(client)
        office = post(client, "/orgs", name="云汀档案馆", node_type="org")["id"]
        people = [
            post(client, "/officials", name=name)["id"]
            for name in ("何予安", "顾宁远", "罗书恒", "夏清妍")
        ]
        for person in people[:3]:
            add_tenure(client, person, "馆员", 202001, 202012, org_node_id=office)
        for a, b, status in (
            (people[0], people[1], "confirmed"),
            (people[0], people[2], "excluded"),
            (people[0], people[3], "confirmed"),
        ):
            post(
                client,
                "/manual-relations",
                official_a_id=a,
                official_b_id=b,
                relation_type="other",
                status=status,
            )
        result = read(client, "/relations/summary", limit=1)
        assert (result["total"], result["confirmed"]) == (2, 1)
        (edge,) = result["edges"]
        expected = min(
            tuple(sorted(pair)) for pair in ((people[0], people[1]), (people[1], people[2]))
        )
        assert (edge["official_a_id"], edge["official_b_id"]) == expected
        assert {node["id"] for node in result["nodes"]} == set(expected)
        assert edge["evidence"][0]["org_name"] == "云汀档案馆"
        assert edge["evidence"][0]["overlap_months"] == 12
        assert client.get("/api/relations/summary", params={"limit": 1000}).status_code == 422


@pytest.mark.parametrize(
    "quote",
    [
        "李甲于2021年1月至2021年12月任陈丙的秘书。",
        "李甲于2021年1月至2021年12月，任陈丙的秘书。",
        "2021年1月至2021年12月，李甲任陈丙的秘书。",
    ],
)
def test_secretary_evidence_stays_with_its_subject(instance, quote):
    with instance.client() as client:
        instance.login(client)
        a, b = [post(client, "/officials", name=name)["id"] for name in ("李甲", "陈丙")]
        add_tenure(
            client,
            a,
            "办公室秘书",
            201801,
            202012,
            source_quote="李甲任办公室秘书，王乙任陈丙的秘书。",
        )
        assert read(client, f"/officials/{a}/relations") == {"items": []}
        add_tenure(client, a, "秘书", 202101, 202112, source_quote=quote)
        (edge,) = read(client, f"/officials/{a}/relations")["items"]
        assert edge["matched_rules"] == ["SECRETARY_AIDE"]
        assert edge["evidence"][0]["principal_id"] == b


def test_path_limit_prefers_routes_with_confirmed_edges(instance):
    with instance.client() as client:
        instance.login(client)
        ids = sorted(post(client, "/officials", name=f"合成档案{i}")["id"] for i in range(8))
        start, *middles, end = ids
        first = post(client, "/orgs", name="合成先任机构", node_type="org")["id"]
        second = post(client, "/orgs", name="合成后任机构", node_type="org")["id"]
        for person in (start, *middles):
            add_tenure(client, person, "先任", 201801, 201812, org_node_id=first)
        for person in (*middles, end):
            add_tenure(client, person, "后任", 202001, 202012, org_node_id=second)
        post(
            client,
            "/manual-relations",
            status="confirmed",
            relation_type="colleague_team",
            official_a_id=start,
            official_b_id=middles[-1],
        )
        paths = read(client, "/paths", from_id=start, to_id=end)["paths"]
        assert len(paths) == 5
        assert paths[0]["nodes"][1]["id"] == middles[-1]
        assert paths[0]["edges"][0]["manual_status"] == "confirmed"


def test_rank_difference_alone_cannot_turn_coworker_promotion_into_following(instance):
    with instance.client() as client:
        instance.login(client)
        a, b = [post(client, "/officials", name=name)["id"] for name in ("档案员甲", "主管乙")]
        office = post(client, "/orgs", name="合成档案局", node_type="org")["id"]
        add_tenure(client, a, "档案员", 201801, 202012, org_node_id=office, rank_level=4)
        add_tenure(
            client,
            b,
            "主官",
            201801,
            202012,
            org_node_id=office,
            rank_level=7,
            role_type="top_leader",
        )
        add_tenure(client, a, "档案主管", 202101, 202312, org_node_id=office, rank_level=5)
        (edge,) = read(client, f"/officials/{a}/relations")["items"]
        assert edge["matched_rules"] == ["CO_ORG_TEAM"]


def test_year_end_does_not_hide_transfer_with_precise_later_appointments(instance):
    with instance.client() as client:
        instance.login(client)
        cities = [
            post(client, "/orgs", name=name, node_type="region", region_level="city")["id"]
            for name in ("合成旧市", "合成新市")
        ]
        old, senior_new, junior_new = [
            post(client, "/orgs", name=name, node_type="org", region_id=region)["id"]
            for name, region in zip(
                ("合成旧局", "合成新一局", "合成新二局"),
                (cities[0], cities[1], cities[1]),
                strict=True,
            )
        ]
        a, b = [post(client, "/officials", name=name)["id"] for name in ("赴任甲", "赴任乙")]
        add_tenure(client, a, "原职", 201801, 2020, org_node_id=old, rank_level=4)
        add_tenure(client, b, "原主官", 201801, 2020, org_node_id=old, rank_level=7)
        add_tenure(client, b, "先任", 202101, 202312, org_node_id=senior_new, rank_level=7)
        add_tenure(client, a, "后任", 202106, 202312, org_node_id=junior_new, rank_level=4)
        (edge,) = read(client, f"/officials/{a}/relations")["items"]
        follows = [proof for proof in edge["evidence"] if proof["rule"] == "FOLLOW_PROMOTION"]
        assert [proof["follow_lag_months"] for proof in follows] == [5]


def test_county_co_working_months_do_not_count_again_in_the_parent_city(instance):
    with instance.client() as client:
        instance.login(client)
        city = post(client, "/orgs", name="合成市", node_type="region", region_level="city")["id"]
        offices = []
        for suffix in ("甲", "乙"):
            county = post(
                client,
                "/orgs",
                name=f"合成{suffix}县",
                node_type="region",
                region_level="county",
                parent_id=city,
            )["id"]
            offices.append(
                post(client, "/orgs", name=f"合成{suffix}局", node_type="org", region_id=county)[
                    "id"
                ]
            )
        a, b = [post(client, "/officials", name=name)["id"] for name in ("共事甲", "共事乙")]
        add_tenure(client, a, "甲职务", 202001, 202012, org_node_id=offices[0])
        add_tenure(client, b, "乙职务", 202001, 202012, org_node_id=offices[0])
        add_tenure(client, b, "乙兼任", 202001, 202012, org_node_id=offices[1], is_concurrent=True)
        (edge,) = read(client, f"/officials/{a}/relations")["items"]
        assert edge["matched_rules"] == ["CO_ORG_TEAM"]


def test_archive_refreshes_active_groups_across_the_month_boundary(instance, monkeypatch):
    with instance.client() as client:
        instance.login(client)
        monkeypatch.setattr("backend.relations.current_month", lambda: 201801)
        a = post(client, "/officials", name="在任甲")["id"]
        add_tenure(client, a, "职务一", 201801, None, is_current=True, rank_level=5)
        add_tenure(client, a, "职务二", 201801, None, is_current=True, rank_level=4)
        assert not read(client, f"/officials/{a}")["tenure_groups"]
        monkeypatch.setattr("backend.relations.current_month", lambda: 201802)
        (group,) = read(client, f"/officials/{a}")["tenure_groups"]
        assert group["max_rank_level"] == 5


def test_same_month_upgrade_rebuilds_previous_relation_cache_once(instance, monkeypatch):
    monkeypatch.setattr("backend.relations.current_month", lambda: 202001)
    with instance.client() as client:
        assert instance.login(client).is_success
        org = post(client, "/orgs", name="合成档案室", node_type="org")["id"]
        first = post(client, "/officials", name="核验人员甲")["id"]
        second = post(client, "/officials", name="核验人员乙")["id"]
        for person in (first, second):
            add_tenure(client, person, "馆员", 201701, 201901, org_node_id=org)
        args = {"focus_id": first, "max_tier": 3}
        initial = read(client, "/graph", **args)
        assert len(initial["edges"]) == 1
        with client.app.state.database.write() as conn:
            conn.execute("DELETE FROM relation_edges")
            conn.execute(
                "UPDATE relation_clock SET policy_digest=?", (sha256(POLICY.encode()).hexdigest(),)
            )
        assert read(client, "/graph", **args) == initial
        with client.app.state.database.write() as conn:
            conn.execute(
                "CREATE TRIGGER prevent_rebuild BEFORE DELETE ON relation_edges "
                "BEGIN SELECT RAISE(ABORT, 'unexpected cache rebuild'); END"
            )
        assert read(client, "/graph", **args) == initial


def test_certain_parallel_periods_group_and_same_month_without_evidence_stays_separate(instance):
    with instance.client() as client:
        instance.login(client)
        person = post(client, "/officials", name="同期任职人物")["id"]
        path = f"/officials/{person}"
        for rank, start, end in (
            (6, 202001, 202012),
            (3, 202004, 202008),
            (4, 202201, 202201),
            (5, 202201, 202201),
        ):
            post(
                client,
                path + "/tenures",
                title=f"合成任职{rank}",
                rank_level=rank,
                start_ym=start,
                end_ym=end,
            )
        detail = read(client, path)
        (group,) = detail["tenure_groups"]
        assert group["max_rank_level"] == 6
        assert {
            job["rank_level"] for job in detail["tenures"] if job["tenure_group_id"] == group["id"]
        } == {3, 6}


def test_ac07_merging_orgs_rebuilds_edges_with_canonical_evidence(instance):
    with instance.client() as client:
        instance.login(client)
        left = post(client, "/officials", name="仿真甲")["id"]
        right = post(client, "/officials", name="仿真乙")["id"]
        first = post(client, "/orgs", name="仿真旧名", node_type="org")["id"]
        second = post(client, "/orgs", name="仿真标准机构", node_type="org")["id"]
        for person, office in ((left, first), (right, second)):
            post(
                client,
                f"/officials/{person}/tenures",
                title="职务",
                org_node_id=office,
                start_ym=202001,
                end_ym=202012,
            )
        assert read(client, f"/officials/{left}/relations") == {"items": []}
        merged = client.post(f"/api/orgs/{first}/merge", json={"target_id": second})
        assert merged.is_success
        assert read(client, f"/officials/{left}")["tenures"][0]["org_node_id"] == second
        (edge,) = read(client, f"/officials/{left}/relations")["items"]
        assert edge["matched_rules"] == ["CO_ORG_TEAM"]
        assert edge["evidence"][0]["org_name"] == "仿真标准机构"


def test_ac09_graph_filters_evidence_and_paths_use_only_shortest_forward_order(instance):
    with instance.client() as client:
        instance.login(client)
        left, middle, right = (
            post(client, "/officials", name=f"仿真档案{index}")["id"] for index in range(3)
        )
        for people, year in (((left, middle), 2020), ((middle, right), 2021)):
            office = post(client, "/orgs", name=f"合成机构{year}", node_type="org")["id"]
            for person in people:
                post(
                    client,
                    f"/officials/{person}/tenures",
                    title="合成职务",
                    org_node_id=office,
                    start_ym=year * 100 + 1,
                    end_ym=year * 100 + 12,
                )
        graph = read(client, "/graph", focus_id=left, depth=2, start_ym=202001, end_ym=202012)
        assert {row["id"] for row in graph["nodes"]} == {left, middle}
        assert len(graph["edges"]) == 1
        (result,) = read(client, "/paths", from_id=right, to_id=left)["paths"]
        assert [row["id"] for row in result["nodes"]] == [right, middle, left]
        assert [edge["evidence"][0]["start_ym"] for edge in result["edges"]] == [202101, 202001]
        assert (
            read(
                client,
                "/paths",
                from_id=right,
                to_id=left,
                start_ym=202001,
                end_ym=202012,
            )["paths"]
            == []
        )
        suspected = post(
            client,
            "/manual-relations",
            official_a_id=left,
            official_b_id=right,
            status="high_suspect",
            direction="a_to_b",
        )
        assert len(read(client, "/paths", from_id=left, to_id=right)["paths"][0]["edges"]) == 2
        (direct,) = read(client, "/paths", from_id=left, to_id=right, max_tier=2)["paths"]
        assert len(direct["edges"]) == 1 and direct["edges"][0]["manual_status"] == "high_suspect"
        confirmed = client.patch(
            f"/api/manual-relations/{suspected['id']}", json={"status": "confirmed"}
        )
        assert confirmed.is_success
        assert len(read(client, "/paths", from_id=left, to_id=right)["paths"][0]["edges"]) == 1


def test_explicit_secretary_retracts_when_name_becomes_ambiguous_and_restores_on_rename(instance):
    with instance.client() as client:
        instance.login(client)
        aide = post(client, "/officials", name="仿真秘书")["id"]
        known = post(client, "/officials", name="仿真主官")["id"]
        post(client, f"/officials/{aide}/tenures", title="秘书", explicit_principal_name="仿真主官")
        assert len(read(client, f"/officials/{aide}/relations")["items"]) == 1
        duplicate = post(client, "/officials", name="仿真主官")["id"]
        assert read(client, f"/officials/{aide}/relations") == {"items": []}
        assert client.patch(f"/api/officials/{duplicate}", json={"name": "仿真新名"}).is_success
        (edge,) = read(client, f"/officials/{aide}/relations")["items"]
        assert {edge["official_a_id"], edge["official_b_id"]} == {aide, known}
