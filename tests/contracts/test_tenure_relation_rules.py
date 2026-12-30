from datetime import UTC, datetime

import pytest

CO_ORG = "CO_ORG_TEAM"
SECRETARY = "SECRETARY_AIDE"
CO_REGION = "CO_REGION"
FOLLOW = "FOLLOW_PROMOTION"
BACKGROUND = "BACKGROUND_LINK"
EVIDENCE_FIELDS = {
    "rule",
    "start_ym",
    "end_ym",
    "overlap_months",
    "org_name",
    "region_name",
    "official_a_title",
    "official_b_title",
    "official_a_rank_level",
    "official_b_rank_level",
    "follow_lag_months",
    "is_fuzzy_edge",
    "precision_note",
}


@pytest.fixture
def archive(security_instance, monkeypatch):
    monkeypatch.delenv("APP_PUBLIC_ORIGIN", raising=False)
    with security_instance.client() as client:
        assert security_instance.login(client).is_success, "隔离实例登录失败"
        assert client.get("/api/auth/me").status_code == 200
        yield client


def get(client, path, **params):
    response = client.get(f"/api{path}", params=params)
    assert response.status_code == 200, f"GET {path} 应返回 200，实际 {response.status_code}"
    return response.json()


def post(client, path, **data):
    response = client.post(f"/api{path}", json=data)
    assert response.is_success, f"前置写入 {path} 失败：{response.status_code} {response.text}"
    return response.json()


def patch(client, path, **data):
    response = client.patch(f"/api{path}", json=data)
    assert response.is_success, f"更新 {path} 失败：{response.status_code} {response.text}"
    return response.json()


def person(client, name, **fields):
    created = post(client, "/officials", name=name, **fields)
    saved = get(client, f"/officials/{created['id']}")
    assert saved["name"] == name
    assert all(saved[key] == value for key, value in fields.items())
    return saved["id"]


def org(client, name, node_type="org", **fields):
    created = post(client, "/orgs", name=name, node_type=node_type, **fields)
    saved = get(client, f"/orgs/{created['id']}")
    assert (saved["name"], saved["node_type"]) == (name, node_type)
    assert all(saved[key] == value for key, value in fields.items())
    return saved["id"]


def tenure(client, owner, org_id, title, start, end=None, *, rank=4, **fields):
    path = f"/officials/{owner}/tenures"
    facts = {"org_node_id": org_id, "title": title, "rank_level": rank, **fields}
    created = post(client, path, start_ym=start, end_ym=end, **facts)
    saved = get(client, f"{path}/{created['id']}")
    assert all(saved[key] == value for key, value in facts.items() if key != "date_precision")
    assert (saved["raw_start_ym"], saved["raw_end_ym"]) == (start, end)
    return saved


def relations(client, focus):
    return get(client, f"/officials/{focus}/relations")["items"]


def pair_edges(edges, left, right):
    return [
        edge for edge in edges if {edge["official_a_id"], edge["official_b_id"]} == {left, right}
    ]


def relation(edges, left, right):
    matches = pair_edges(edges, left, right)
    assert len(matches) == 1, f"人物对 {left} / {right} 应有一条合成边，实际 {matches}"
    edge = matches[0]
    assert (edge["official_a_id"], edge["official_b_id"]) == tuple(sorted((left, right)))
    assert 0 <= edge["composite_score"] <= 100
    rows = edge["evidence"]
    assert isinstance(rows, list) and rows
    assert all(EVIDENCE_FIELDS <= row.keys() for row in rows)
    assert set(edge["matched_rules"]) == {row["rule"] for row in rows}
    return edge


def evidence(edge, rule):
    rows = [row for row in edge["evidence"] if row["rule"] == rule]
    assert rows, f"规则 {rule} 缺少可追溯证据"
    return rows


def assert_parties(edge, row, expected):
    actual = {
        edge[f"official_{side}_id"]: (
            row[f"official_{side}_title"],
            row[f"official_{side}_rank_level"],
        )
        for side in ("a", "b")
    }
    assert actual == expected


def assert_overlap(rows, *, start, end, months):
    assert min(row["start_ym"] for row in rows) == start
    assert max(row["end_ym"] for row in rows) == end
    assert sum(row["overlap_months"] for row in rows) == months


def test_ac08_three_concurrent_jobs_share_the_highest_rank(archive):
    official = person(archive, "仿真青禾")
    first = org(archive, "仿真一局")
    second = org(archive, "仿真二局")
    main = tenure(archive, official, first, "主职", 201901, 202012, rank=7)
    deputy = tenure(archive, official, first, "兼副职", 201903, 202010, rank=3, is_concurrent=True)
    member = tenure(archive, official, second, "兼委员", 201905, 202011, rank=5, is_concurrent=True)
    detail = get(archive, f"/officials/{official}")
    ids = {main["id"], deputy["id"], member["id"]}
    assert {job["id"] for job in detail["tenures"]} == ids
    groups = {job["tenure_group_id"] for job in detail["tenures"]}
    assert len(groups) == 1 and None not in groups, "三个同期职位应自动归入同一任期组"
    group = next(row for row in detail["tenure_groups"] if row["id"] in groups)
    assert (group["start_ym"], group["end_ym"], group["max_rank_level"]) == (201901, 202012, 7)
    assert detail["highest_rank_level"] == 7


def test_ac08_handover_in_the_same_month_does_not_make_the_posts_concurrent(archive):
    official = person(archive, "仿真秋禾")
    office = org(archive, "仿真交接局")
    first = tenure(archive, official, office, "卸任职务", 201901, 202006, rank=4)
    second = tenure(archive, official, office, "接任职务", 202006, 202012, rank=5)
    detail = get(archive, f"/officials/{official}")
    groups = {job["id"]: job["tenure_group_id"] for job in detail["tenures"]}
    assert groups[first["id"]] is None or groups[first["id"]] != groups[second["id"]]


def test_ac08_archive_preserves_year_precision_and_distinguishes_open_endings(archive):
    official = person(archive, "仿真春禾")
    office = org(archive, "仿真史料局")
    year = tenure(
        archive,
        official,
        office,
        "历任",
        2015,
        2018,
        date_precision="year",
        raw_date_text="2015年至2018年",
    )
    unknown = tenure(archive, official, office, "离任日期缺失", 201901)
    current = tenure(archive, official, office, "现任", 202001, is_current=True)
    assert (year["start_ym"], year["end_ym"], year["start_precision"], year["end_precision"]) == (
        201501,
        201812,
        "year",
        "year",
    )
    assert unknown["end_ym"] is None and unknown["is_current"] is False
    assert current["raw_end_ym"] is None and current["is_current"] is True


def test_ac08_current_ends_this_month_and_unknown_end_does_not_extend(archive):
    clock = datetime.now(UTC)
    start_year, start_month = divmod(clock.year * 12 + clock.month - 6, 12)
    future_year, future_month = divmod(clock.year * 12 + clock.month, 12)
    start = start_year * 100 + start_month + 1
    current_month = clock.year * 100 + clock.month
    future = future_year * 100 + future_month + 1
    office = org(archive, "仿真现职局")
    focus = person(archive, "仿真周期甲")
    current = person(archive, "仿真周期乙")
    unknown = person(archive, "仿真周期丙")
    tenure(archive, focus, office, "对照职务", start, future)
    tenure(archive, current, office, "现任职务", start, is_current=True)
    saved = tenure(archive, unknown, office, "未知终点职务", start)
    assert saved["end_ym"] is None and saved["is_current"] is False
    edges = relations(archive, focus)
    edge = relation(edges, focus, current)
    assert_overlap(evidence(edge, CO_ORG), start=start, end=current_month, months=6)
    assert not pair_edges(edges, focus, unknown)


def test_ac08_union_each_side_before_intersection_does_not_multiply_months_or_score(archive):
    office = org(archive, "仿真并集局")
    left = person(archive, "仿真并集甲")
    right = person(archive, "仿真并集乙")
    control_left = person(archive, "仿真并集丙")
    control_right = person(archive, "仿真并集丁")
    tenure(archive, left, office, "甲主职", 201911, 202008)
    tenure(archive, left, office, "甲兼任", 202005, 202012, is_concurrent=True)
    tenure(archive, right, office, "乙主职", 202001, 202009)
    tenure(archive, right, office, "乙兼任", 202006, 202102, is_concurrent=True)
    tenure(archive, control_left, office, "丙单职", 201911, 202012)
    tenure(archive, control_right, office, "丁单职", 202001, 202102)
    edge = relation(relations(archive, left), left, right)
    reference = relation(relations(archive, control_left), control_left, control_right)
    for item in (edge, reference):
        assert item["tier"] == 1 and set(item["matched_rules"]) == {CO_ORG}
        assert_overlap(evidence(item, CO_ORG), start=202001, end=202012, months=12)
    assert edge["composite_score"] == reference["composite_score"]


def test_ac08_year_boundary_overlap_has_warning_and_uses_point_four_weight(archive):
    office = org(archive, "仿真纪年局")
    focus = person(archive, "仿真纪年甲")
    fuzzy = person(archive, "仿真纪年乙")
    exact = person(archive, "仿真纪年丙")
    tenure(archive, focus, office, "历史职务", 201501, 201812)
    tenure(archive, fuzzy, office, "年份职务", 2018, 2020, date_precision="year")
    tenure(archive, exact, office, "月份职务", 201801, 202012)
    edges = relations(archive, focus)
    fuzzy_edge = relation(edges, focus, fuzzy)
    exact_edge = relation(edges, focus, exact)
    for edge in (fuzzy_edge, exact_edge):
        assert set(edge["matched_rules"]) == {CO_ORG}
        assert_overlap(evidence(edge, CO_ORG), start=201801, end=201812, months=12)
    for row in evidence(fuzzy_edge, CO_ORG):
        assert row["is_fuzzy_edge"] is True
        assert "年份精度擦边，请核实月份" in row["precision_note"]
    assert all(row["is_fuzzy_edge"] is False for row in evidence(exact_edge, CO_ORG))
    assert 55 <= exact_edge["composite_score"] <= 75
    assert fuzzy_edge["composite_score"] == pytest.approx(
        exact_edge["composite_score"] * 0.4, abs=0.5
    )


def test_ac09_lineage_connects_distinct_orgs_and_unlinking_removes_the_clue(archive):
    old = org(archive, "仿真沿革旧机构", lineage_group_id="synthetic-lineage")
    new = org(archive, "仿真沿革新机构")
    left = person(archive, "仿真沿革甲")
    right = person(archive, "仿真沿革乙")
    tenure(archive, left, old, "旧机构职务", 202001, 202006)
    tenure(archive, right, new, "新机构职务", 202004, 202009)
    patch(archive, f"/orgs/{new}", lineage_group_id="synthetic-lineage")
    assert old != new
    assert get(archive, f"/orgs/{new}")["lineage_group_id"] == "synthetic-lineage"
    edge = relation(relations(archive, left), left, right)
    assert edge["tier"] == 1
    rows = evidence(edge, CO_ORG)
    assert_overlap(rows, start=202004, end=202006, months=3)
    assert all(row["org_name"] in {"仿真沿革旧机构", "仿真沿革新机构"} for row in rows)
    patch(archive, f"/orgs/{new}", lineage_group_id=None)
    assert not pair_edges(relations(archive, left), left, right)


def test_ac09_leadership_team_scores_higher_and_evidence_keeps_a_b_on_reverse_lookup(archive):
    team = org(archive, "仿真议事班子", "leadership_body")
    office = org(archive, "仿真一般局")
    left = person(archive, "仿真班子甲")
    right = person(archive, "仿真班子乙")
    regular = person(archive, "仿真班子丙")
    tenure(archive, left, team, "班子主官", 202001, 202012, rank=7, role_type="top_leader")
    tenure(archive, right, team, "班子副职", 202001, 202012, rank=6, role_type="deputy_leader")
    tenure(archive, left, office, "后来职务", 202101, 202112, rank=8)
    tenure(archive, regular, office, "一般同事", 202101, 202112, rank=6)
    for focus in (left, right):
        edge = relation(relations(archive, focus), left, right)
        assert edge["tier"] == 1 and edge["composite_score"] == 72
        rows = evidence(edge, CO_ORG)
        assert_overlap(rows, start=202001, end=202012, months=12)
        for row in rows:
            assert row["org_name"] == "仿真议事班子"
            assert_parties(edge, row, {left: ("班子主官", 7), right: ("班子副职", 6)})
    ordinary = relation(relations(archive, left), left, regular)
    assert 55 <= ordinary["composite_score"] < 72


def test_ac09_explicit_secretary_is_tier_one_without_a_shared_org(archive):
    first = org(archive, "仿真公开一局")
    second = org(archive, "仿真公开二局")
    aide = person(archive, "仿真明示甲")
    leader = person(archive, "仿真明示乙")
    quote = "仿真明示甲在此阶段任仿真明示乙的秘书。"
    source = post(archive, f"/officials/{aide}/sources", raw_text=quote)
    tenure(
        archive,
        aide,
        first,
        "秘书",
        202001,
        202006,
        rank=4,
        role_type="secretary",
        explicit_principal_name="仿真明示乙",
        source_quote=quote,
        source_doc_id=source["id"],
    )
    tenure(archive, leader, second, "负责人", 202001, 202006, rank=7, role_type="top_leader")
    edge = relation(relations(archive, aide), aide, leader)
    assert edge["tier"] == 1 and edge["composite_score"] == 90
    assert set(edge["matched_rules"]) == {SECRETARY}
    rows = evidence(edge, SECRETARY)
    assert_overlap(rows, start=202001, end=202006, months=6)
    for row in rows:
        assert row["org_name"] in {"仿真公开一局", "仿真公开二局"}
        assert_parties(edge, row, {aide: ("秘书", 4), leader: ("负责人", 7)})


def test_ac09_implicit_aide_requires_six_months_and_keeps_both_rules(archive):
    city = org(archive, "仿真幕僚市", "region", region_level="city")
    hub = org(archive, "仿真办公室", region_id=city, admin_level=6, org_category="hub_office")
    government = org(
        archive, "仿真市政厅", region_id=city, admin_level=6, org_category="government"
    )
    aide = person(archive, "仿真结构甲")
    leader = person(archive, "仿真结构乙")
    job = tenure(archive, aide, hub, "综合科职务", 202001, 202006, rank=4, role_type="hub_staff")
    tenure(archive, leader, government, "同期主官", 202001, 202012, rank=7, role_type="top_leader")
    assert job["explicit_principal_name"] is None
    edge = relation(relations(archive, aide), aide, leader)
    assert edge["tier"] == 1 and 72 <= edge["composite_score"] <= 100
    assert set(edge["matched_rules"]) == {SECRETARY, CO_REGION}
    rows = evidence(edge, SECRETARY)
    assert_overlap(rows, start=202001, end=202006, months=6)
    for row in rows:
        assert row["region_name"] == "仿真幕僚市"
        assert_parties(edge, row, {aide: ("综合科职务", 4), leader: ("同期主官", 7)})
    patch(archive, f"/officials/{aide}/tenures/{job['id']}", end_ym=202005)
    assert not pair_edges(relations(archive, aide), aide, leader)


@pytest.mark.parametrize(
    ("level", "end", "rank", "lower_rank", "short_end", "months", "minimum", "cap"),
    [
        ("city", 202006, 4, 4, 202005, 6, 45, 65),
        ("province", 202012, 6, 5, 202011, 12, 38, 55),
    ],
    ids=["city-six-months", "province-rank-and-duration-guard"],
)
def test_ac09_cross_department_region_thresholds(
    archive,
    level,
    end,
    rank,
    lower_rank,
    short_end,
    months,
    minimum,
    cap,
):
    region = org(archive, "仿真跨部门区划", "region", region_level=level)
    first = org(archive, "仿真甲部门", region_id=region)
    second = org(archive, "仿真乙部门", region_id=region)
    focus = person(archive, "仿真同域甲")
    qualified = person(archive, "仿真同域乙")
    short = person(archive, "仿真同域丙")
    tenure(archive, focus, first, "甲部门岗位", 202001, end, rank=rank, role_type="dept_head")
    tenure(archive, qualified, second, "乙部门岗位", 202001, end, rank=rank, role_type="dept_head")
    tenure(archive, short, second, "短任岗位", 202001, short_end, rank=rank)
    if level == "province":
        junior = person(archive, "仿真同域丁")
        tenure(archive, junior, second, "低职级岗位", 202001, end, rank=lower_rank)
    edges = relations(archive, focus)
    edge = relation(edges, focus, qualified)
    assert edge["tier"] == 2 and minimum <= edge["composite_score"] <= cap
    assert set(edge["matched_rules"]) == {CO_REGION}
    rows = evidence(edge, CO_REGION)
    assert_overlap(rows, start=202001, end=end, months=months)
    for row in rows:
        assert row["region_name"] == "仿真跨部门区划"
        assert_parties(edge, row, {focus: ("甲部门岗位", rank), qualified: ("乙部门岗位", rank)})
    assert not pair_edges(edges, focus, short)
    if level == "province":
        assert not pair_edges(edges, focus, junior)


def test_ac09_following_transfer_at_24_months_keeps_history_when_window_is_exceeded(archive):
    old_city = org(archive, "仿真原任市", "region", region_level="city")
    new_city = org(archive, "仿真调入市", "region", region_level="city")
    old = org(archive, "仿真原任局", region_id=old_city)
    lead_destination = org(archive, "仿真调入一局", region_id=new_city)
    follow_destination = org(archive, "仿真调入二局", region_id=new_city)
    follower = person(archive, "仿真调动甲")
    leader = person(archive, "仿真调动乙")
    tenure(archive, follower, old, "原任下级", 202001, 202012, rank=5)
    tenure(archive, leader, old, "原任主官", 202001, 202012, rank=7, role_type="top_leader")
    tenure(archive, leader, lead_destination, "先调职务", 202101, 202212, rank=7)
    followed = tenure(archive, follower, follow_destination, "后调职务", 202301, 202312, rank=5)
    edge = relation(relations(archive, follower), follower, leader)
    assert edge["tier"] == 1 and 85 <= edge["composite_score"] <= 100
    assert set(edge["matched_rules"]) == {CO_ORG, FOLLOW}
    assert any(
        row["follow_lag_months"] == 24 and row["region_name"] == "仿真调入市"
        for row in evidence(edge, FOLLOW)
    )
    patch(archive, f"/officials/{follower}/tenures/{followed['id']}", start_ym=202302)
    recalculated = relation(relations(archive, follower), follower, leader)
    assert set(recalculated["matched_rules"]) == {CO_ORG}


def test_ac09_promotion_compares_tenure_group_maxima_not_the_lower_concurrent_title(archive):
    old = org(archive, "仿真原岗位局")
    lead_old = org(archive, "仿真原主官局")
    office = org(archive, "仿真提任局")
    aide = person(archive, "仿真提任甲")
    leader = person(archive, "仿真提任乙")
    tenure(
        archive,
        aide,
        old,
        "较低级别秘书职务",
        201901,
        202012,
        rank=3,
        role_type="secretary",
        explicit_principal_name="仿真提任乙",
        source_quote="仿真提任甲曾任仿真提任乙的秘书。",
    )
    tenure(archive, aide, old, "同期较高级别职务", 201901, 202012, rank=5, is_concurrent=True)
    tenure(archive, leader, lead_old, "原主官职务", 201901, 202012, rank=7, role_type="top_leader")
    tenure(archive, leader, office, "晋升职务", 202101, 202312, rank=8, role_type="top_leader")
    later = tenure(archive, aide, old, "后续职务", 202201, 202312, rank=5)
    edge = relation(relations(archive, aide), aide, leader)
    assert SECRETARY in edge["matched_rules"] and FOLLOW not in edge["matched_rules"]
    patch(archive, f"/officials/{aide}/tenures/{later['id']}", rank_level=6)
    promoted = relation(relations(archive, aide), aide, leader)
    assert promoted["tier"] == 1 and 90 <= promoted["composite_score"] <= 100
    assert {SECRETARY, FOLLOW} <= set(promoted["matched_rules"])
    assert promoted["composite_score"] > edge["composite_score"]
    assert evidence(promoted, FOLLOW)


@pytest.mark.parametrize(("kind", "score"), [("training", 40), ("education", 30), ("hometown", 20)])
def test_ac09_background_returns_tier_three_with_only_supported_facts(archive, kind, score):
    if kind == "hometown":
        home = org(archive, "仿真故里县", "region", region_level="county")
        a = person(archive, "仿真背景甲", hometown_region_id=home)
        b = person(archive, "仿真背景乙", hometown_region_id=home)
    else:
        a = person(archive, "仿真背景甲")
        b = person(archive, "仿真背景乙")
        site = org(
            archive,
            "仿真研习院",
            "school",
            org_category="training" if kind == "training" else "other",
        )
        tenure(
            archive,
            a,
            site,
            "甲学员",
            202001,
            202003,
            rank=0,
            record_kind=kind,
            role_type="student",
        )
        tenure(
            archive,
            b,
            site,
            "乙学员",
            202003,
            202006,
            rank=0,
            record_kind=kind,
            role_type="student",
        )
    edge = relation(relations(archive, a), a, b)
    assert edge["tier"] == 3 and edge["composite_score"] == score
    assert set(edge["matched_rules"]) == {BACKGROUND}
    rows = evidence(edge, BACKGROUND)
    if kind == "hometown":
        for row in rows:
            assert row["region_name"] == "仿真故里县"
            assert row["start_ym"] is row["end_ym"] is row["overlap_months"] is None
            assert_parties(edge, row, {a: (None, None), b: (None, None)})
    else:
        assert_overlap(rows, start=202003, end=202003, months=1)
        for row in rows:
            assert row["org_name"] == "仿真研习院"
            assert_parties(edge, row, {a: ("甲学员", 0), b: ("乙学员", 0)})


def test_ac09_confirmed_stays_first_and_excluded_stays_hidden_after_fact_edit(archive):
    focus = person(archive, "仿真覆写甲")
    confirmed = person(archive, "仿真覆写乙")
    excluded = person(archive, "仿真覆写丙")
    higher_score = person(archive, "仿真覆写丁")
    first = org(archive, "仿真确认局")
    second = org(archive, "仿真排除局")
    third = org(archive, "仿真高分班子", "leadership_body")
    tenure(archive, focus, first, "早期职务", 201801, 201812)
    tenure(archive, focus, second, "中期职务", 201901, 201912)
    tenure(archive, focus, third, "后期班子主官", 202001, 202012, rank=7, role_type="top_leader")
    first_job = tenure(archive, confirmed, first, "前同事", 201801, 201803)
    second_job = tenure(archive, excluded, second, "同期同事", 201901, 201906)
    tenure(
        archive,
        higher_score,
        third,
        "后期班子副职",
        202001,
        202012,
        rank=6,
        role_type="deputy_leader",
    )
    statuses = {}
    for peer, status in ((confirmed, "confirmed"), (excluded, "excluded")):
        saved = post(
            archive,
            "/manual-relations",
            official_a_id=peer,
            official_b_id=focus,
            relation_type="colleague_team",
            status=status,
        )
        statuses[saved["id"]] = status
    assert {
        row["id"]: row["status"]
        for row in get(archive, "/manual-relations", official_id=focus)["items"]
    } == statuses

    before = relations(archive, focus)
    old_edge = relation(before, focus, confirmed)
    assert old_edge["manual_status"] == "confirmed"
    assert_overlap(evidence(old_edge, CO_ORG), start=201801, end=201803, months=3)
    assert not pair_edges(before, focus, excluded)
    patch(archive, f"/officials/{confirmed}/tenures/{first_job['id']}", end_ym=201804)
    patch(archive, f"/officials/{excluded}/tenures/{second_job['id']}", end_ym=201909)

    after = relations(archive, focus)
    kept = relation(after, focus, confirmed)
    stronger = relation(after, focus, higher_score)
    assert after[0] == kept and kept["manual_status"] == "confirmed"
    assert_overlap(evidence(kept, CO_ORG), start=201801, end=201804, months=4)
    assert stronger["tier"] == 1
    assert not pair_edges(after, focus, excluded)
    assert not pair_edges(relations(archive, excluded), focus, excluded)
    graph = get(archive, "/graph", focus_id=focus, depth=1)
    assert not pair_edges(graph["edges"], focus, excluded)
    assert relation(graph["edges"], focus, confirmed)["manual_status"] == "confirmed"
    assert get(archive, "/paths", from_id=focus, to_id=excluded)["paths"] == []

    exclusion_id = next(key for key, status in statuses.items() if status == "excluded")
    removed = archive.delete(f"/api/manual-relations/{exclusion_id}")
    assert removed.is_success
    restored = relation(relations(archive, focus), focus, excluded)
    assert_overlap(evidence(restored, CO_ORG), start=201901, end=201909, months=9)
