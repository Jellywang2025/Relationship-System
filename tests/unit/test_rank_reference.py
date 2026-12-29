import json

import pytest

from backend.rank_reference import temporary_appointment
from backend.relations_tenure import rank_suggestion
from backend.settings import RuntimeSettings

LEGACY_REFERENCE = (
    "11 正国级；10 副国级；9 正省部级；8 副省部级；7 正厅局级；"
    "6 副厅局级；5 正县处级；4 副县处级；3 正乡科级；2 副乡科级；1 科员；0 未知。"
)
ORG = "牒澜县人民政府"
TITLE = "常务副县长"
PERSON = "简澈苒"
QUOTE = f"2016年4月至2018年6月任{ORG}{TITLE}。"


def employment(org, title, **fields):
    return {
        "raw_org_name": org,
        "title": title,
        "role_type": "other",
        "is_acting": False,
        "record_kind": "employment",
        **fields,
    }


@pytest.mark.parametrize(
    ("org", "title", "expected"),
    [
        ("砚芒省财政厅", "厅长", 7),
        ("砚芒省财政厅", "副厅长", 6),
        ("砚芒省财政厅", "预算处处长", 5),
        ("砚芒省财政厅", "副处长", 4),
        ("星槛市人民政府", "副市长", 6),
        ("星槛市委", "市委副书记", 6),
        ("星槛市生态环境局", "副局长", 4),
        ("星槛市委办公室", "主任", 5),
        ("潋砚市（地级市）人民政府", "市长", 7),
        ("琅笙市（县级市）人民政府", "副市长", 4),
        ("琅笙市（直辖市）人民政府", "副市长", 8),
        ("橘磴镇人民政府", "副镇长", 2),
        ("中共牒澜县委员会", "书记", 5),
        ("中共牒澜县委员会", "副书记", 4),
        ("澄甫省人民代表大会常务委员会", "副主任", 8),
        (ORG, TITLE, 4),
    ],
)
def test_default_suggests_rank_for_the_position_and_institution_class(org, title, expected):
    reference = RuntimeSettings().rank_reference
    assert rank_suggestion(employment(org, title), None, reference) == expected


@pytest.mark.parametrize(
    "row",
    [
        employment("星槛市（层级待核）人民政府", "市长"),
        employment("星槛市（副省级市）交通运输局", "局长"),
        employment("星槛市人民政府", "市长", source_quote="任县级市星槛市人民政府市长。"),
        employment("砚芒省财政厅", "综合事务协调员", role_type="top_leader"),
        employment("砚芒省财政厅", "党组成员"),
        employment("砚芒省财政厅", "厅长助理"),
        employment("砚芒省财政厅", "厅长", record_kind="training"),
        employment("砚芒省财政厅", "代理厅长"),
        employment("砚芒省财政厅", "厅长", source_quote="借调至砚芒省财政厅任厅长。"),
        employment("砚芒省财政厅", "厅长", is_acting=True),
        employment("青楫大学", "校长", role_type="top_leader"),
        employment("牒澜县国资产业服务有限公司", "董事长", role_type="top_leader"),
        employment("砚芒省财政厅预算处", "主任"),
        employment("牒澜县人民政府项目联席会议办公室", "主任"),
        employment("砚芒省财政厅", "副局长"),
    ],
)
def test_unconfirmed_scope_or_position_stays_unknown(row):
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 0


@pytest.mark.parametrize("action", ["挂职担任", "借调至", "代行职务"])
def test_temporary_actions_do_not_inherit_the_regular_post_rank(action):
    reference = RuntimeSettings().rank_reference
    assert rank_suggestion(employment(ORG, TITLE), None, reference, action=action) == 0


def test_explicit_rank_and_confirmed_institution_take_precedence():
    reference = RuntimeSettings().rank_reference
    verified = {"name": ORG, "admin_level": 6}
    assert rank_suggestion(employment(ORG, TITLE), verified, reference) == 5
    researcher = employment(ORG, "政策研究员", role_type="dept_head")
    assert rank_suggestion(researcher, verified, reference) == 0
    row = employment(ORG, TITLE, source_quote=f"任{ORG}{TITLE}（正县处级）。")
    assert rank_suggestion(row, None, reference) == 5


def test_exact_custom_reference_and_canonical_aliases_keep_their_meaning():
    source = json.dumps(
        {
            "organizations": [{"name": "楹溪大学", "aliases": ["楹大"]}],
            "ranks": {"楹溪大学": {"校长": 7, "副校长": 0}},
        }
    )
    assert rank_suggestion(employment("楹大", "校长"), None, source) == 7
    assert rank_suggestion(employment("楹大", "副校长"), None, source) == 0
    assert rank_suggestion(employment(ORG, TITLE), None, json.dumps({ORG: {TITLE: 0}})) == 0
    assert rank_suggestion(employment(ORG, TITLE), None, "保留给人工核对的旧备注") == 0
    assert rank_suggestion(employment(ORG, TITLE), None, LEGACY_REFERENCE) == 4


def test_another_institution_with_the_same_title_does_not_supply_explicit_rank():
    row = employment(
        "星槛县财政局",
        "局长",
        source_quote="任星槛县财政局局长；曾任砚芒市财政局局长（正县处级）。",
    )
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 3


def test_explicit_rank_can_share_the_standard_institution_prefix():
    row = employment("星槛市委", "市委副书记", source_quote="任星槛市委副书记（正厅局级）。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 7


def test_leading_secondment_clause_qualifies_the_next_appointment():
    row = employment(ORG, TITLE, source_quote=f"到牒澜县挂职锻炼，任{ORG}{TITLE}。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 0
    permanent = employment(ORG, TITLE, source_quote=f"结束挂职锻炼，任{ORG}{TITLE}。")
    assert rank_suggestion(permanent, None, RuntimeSettings().rank_reference) == 4


def test_custom_rank_can_specify_exactly_the_temporary_title():
    reference = json.dumps({ORG: {"挂职副县长": 4, "副县长": 5}})
    assert rank_suggestion(employment(ORG, "挂职副县长"), None, reference) == 4
    assert rank_suggestion(employment(ORG, "副县长"), None, reference, action="挂职") == 0


def test_verified_special_city_level_takes_priority_over_the_city_default():
    name = "星槛市人民政府"
    verified = {"name": name, "admin_level": 8}
    assert (
        rank_suggestion(employment(name, "副市长"), verified, RuntimeSettings().rank_reference) == 7
    )


def test_canonical_lookup_preserves_explicit_locality_in_the_original_name():
    canonical = {"name": "潋砚市人民政府", "admin_level": 0}
    row = employment("潋砚市（县级市）人民政府", "副市长")
    assert rank_suggestion(row, canonical, RuntimeSettings().rank_reference) == 4


def test_catalog_fills_unknown_level_for_the_same_canonical_institution():
    canonical = {"name": "潋砚市人民政府", "admin_level": 0}
    reference = json.loads(RuntimeSettings().rank_reference)
    reference["organizations"] = [{"name": canonical["name"], "admin_level": 8}]
    row = employment("潋砚市府", "副市长")
    assert rank_suggestion(row, canonical, json.dumps(reference)) == 7


def test_explicit_rank_maps_full_party_name_and_short_title_prefix():
    name = "中共潋砚市委员会"
    row = employment(name, "市委副书记", source_quote=f"任{name}副书记（正厅局级）。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 7


def test_explicit_rank_does_not_cross_a_suffix_match_inside_another_institution():
    name = "潋砚市人民政府"
    row = employment(
        name, "副市长", source_quote=f"任{name}副市长；曾任新{name}副市长（正厅局级）。"
    )
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 6


def test_secondment_to_the_same_org_can_precede_the_title_clause():
    row = employment(ORG, TITLE, source_quote=f"借调至{ORG}，任{ORG}{TITLE}。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 0


def test_representative_office_title_is_not_an_acting_appointment():
    name = "晴峡产业联络中心"
    reference = json.dumps({name: {"代表处主任": 5}})
    assert rank_suggestion(employment(name, "代表处主任"), None, reference) == 5
    assert not temporary_appointment(employment(name, "代表处主任"), "任")
    assert temporary_appointment(employment(name, "代主任"), "任")


def test_explicit_grade_after_the_appointment_formula():
    name = "潋砚市人民政府"
    row = employment(name, "副市长", source_quote=f"决定任命{PERSON}为{name}副市长（正厅局级）。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 7


def test_conflicting_county_level_statement_blocks_the_city_default():
    name = "潋砚市人民政府"
    row = employment(name, "副市长", source_quote=f"任{name}副市长（该市为县级行政区）。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 0


def test_secondment_destination_establishes_institution_for_the_next_clause():
    name = "潋砚市财政局"
    row = employment(name, "副局长", source_quote=f"借调至{name}，任副局长。")
    assert rank_suggestion(row, None, RuntimeSettings().rank_reference) == 0
    permanent = employment(name, "副局长", source_quote=f"借调至{name}，后来正式任{name}副局长。")
    assert rank_suggestion(permanent, None, RuntimeSettings().rank_reference) == 4


@pytest.mark.parametrize(
    ("quote", "rank"),
    [
        ("借调期满后正式任{org}副局长。", 4),
        ("完成为期一年的借调，任{org}副局长。", 4),
        ("尚未完成为期一年的借调，任{org}副局长。", 0),
        ("未能完成为期一年的借调，任{org}副局长。", 0),
        ("为期一年的借调期间，任{org}副局长。", 0),
        ("完成手头工作后继续借调，任{org}副局长。", 0),
    ],
)
def test_ended_secondment_does_not_block_the_following_regular_appointment(quote, rank):
    name = "雾杷市财政局"
    row = employment(name, "副局长", source_quote=quote.format(org=name))
    confirmed = {"name": name, "admin_level": 5}
    assert rank_suggestion(row, confirmed, RuntimeSettings().rank_reference, action="任") == rank


def stage_review(client, draft):
    response = client.post("/api/ingestion/tasks", json={"input_raw_text": f"{PERSON}。{QUOTE}"})
    assert response.status_code == 201, response.text
    task_id = response.json()["id"]
    # 预置独立合成抽取结果，审核与设置继续走原应用入口。
    with client.app.state.database.write() as conn:
        conn.execute(
            "UPDATE ingestion_tasks SET status='pending_review', draft_json=? WHERE id=?",
            (json.dumps(draft), task_id),
        )
    return f"/api/ingestion/tasks/{task_id}"


@pytest.fixture
def rank_review(instance):
    draft = {
        "official": {"name": PERSON, "name_quote": PERSON},
        "tenures": [
            {
                "raw_org_name": ORG,
                "title": TITLE,
                "start_text": "2016年4月",
                "end_text": "2018年6月",
                "source_quote": QUOTE,
            }
        ],
    }
    with instance.client() as client:
        assert instance.login(client).is_success
        yield client, stage_review(client, draft)


def review_row(client, endpoint):
    response = client.get(endpoint)
    assert response.is_success, response.text
    (row,) = response.json()["draft"]["tenures"]
    return row


def set_reference(client, reference):
    response = client.patch("/api/settings", json={"rank_reference": reference})
    assert response.is_success, response.text
    return response.json()["rank_reference"]


def test_settings_default_reset_and_official_review_use_the_same_reference(rank_review):
    client, endpoint = rank_review
    default = client.get("/api/settings").json()["rank_reference"]
    assert isinstance(json.loads(default), dict)
    assert default == RuntimeSettings().rank_reference
    assert review_row(client, endpoint)["rank_level"] == 4

    override = json.dumps({ORG: {TITLE: 6}})
    assert set_reference(client, override) == override
    assert review_row(client, endpoint)["rank_level"] == 6

    set_reference(client, LEGACY_REFERENCE)
    assert client.get("/api/settings").json()["rank_reference"] == default
    assert review_row(client, endpoint)["rank_level"] == 4

    set_reference(client, override)
    response = client.post("/api/settings/reset-defaults")
    assert response.is_success, response.text
    assert response.json()["rank_reference"] == default
    assert review_row(client, endpoint)["rank_level"] == 4

    committed = client.post(
        endpoint + "/commit",
        json={
            "revision": client.get(endpoint).json()["revision"],
            "decision": "new",
            "tenures": [
                {
                    "raw_org_name": ORG,
                    "title": TITLE,
                    "start_ym": 201604,
                    "end_ym": 201806,
                    "source_quote": QUOTE,
                    "rank_level": 5,
                }
            ],
        },
    )
    assert committed.is_success, committed.text
    set_reference(client, override)
    profile = client.get(f"/api/officials/{committed.json()['official_id']}").json()
    assert profile["tenures"][0]["rank_level"] == 5


def test_preview_leaves_rank_unknown_when_multiple_standard_institutions_match(rank_review):
    client, endpoint = rank_review
    for level in (5, 6):
        response = client.post(
            "/api/orgs",
            json={
                "name": ORG,
                "node_type": "org",
                "org_category": "government",
                "admin_level": level,
            },
        )
        assert response.is_success, response.text
        row = review_row(client, endpoint)
        if level == 5:
            assert row["org_exact"]["id"] == response.json()["id"]
            assert row["rank_level"] == 4
    assert len(row["org_choices"]) == 2
    assert row["org_exact"] is None
    assert row["rank_level"] == 0
