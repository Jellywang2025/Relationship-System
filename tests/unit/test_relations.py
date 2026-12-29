def post(client, path, **payload):
    response = client.post("/api" + path, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def read(client, path, **params):
    response = client.get("/api" + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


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
