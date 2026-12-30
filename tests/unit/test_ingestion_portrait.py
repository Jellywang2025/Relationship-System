import json
import sqlite3
from hashlib import sha256

import pytest

from backend.ingestion import process_next
from tests.unit.test_ingestion import RAW as ORIGINAL_TENURES
from tests.unit.test_ingestion import TASKS, details, fixture_draft, post, reply, setup_model
from tests.unit.test_ingestion import offline as offline

NAME = "余澄霁"
HOME = "合成澜川"
EDUCATION = {"school": "合成晨星大学", "major": "公共管理", "degree": "硕士"}
GENDER_QUOTE = "性别：女"
ETHNICITY_QUOTE = "民族：满族"
HOME_QUOTE = "籍贯：" + HOME
EDUCATION_QUOTE = "毕业于合成晨星大学公共管理专业，获硕士学历"
JOB = "2017年2月至2020年3月任合成星湾市档案局副局长"
RAW = f"{NAME}，{GENDER_QUOTE}，{ETHNICITY_QUOTE}，{HOME_QUOTE}。{EDUCATION_QUOTE}。{JOB}。"
EVIDENCE = {
    "gender_quote": GENDER_QUOTE,
    "ethnicity_quote": ETHNICITY_QUOTE,
    "hometown_text": HOME,
    "hometown_quote": HOME_QUOTE,
    "education_quotes": [EDUCATION_QUOTE],
}
ORIGINAL_EDUCATION_QUOTE = "兰岫学院历史专业本科"
ORIGINAL_PORTRAIT = "沈汐如，女，汉族，兰岫市人，兰岫学院历史专业本科。" + ORIGINAL_TENURES
ORIGINAL_EDUCATION = {"school": "兰岫学院", "major": "历史", "degree": "本科"}


def draft_with_portrait():
    return {
        "official": {
            "name": NAME,
            "name_quote": NAME,
            "gender": "女",
            "gender_quote": GENDER_QUOTE,
            "ethnicity": "满族",
            "ethnicity_quote": ETHNICITY_QUOTE,
            "hometown_text": HOME,
            "hometown_quote": HOME_QUOTE,
            "education": [{**EDUCATION, "source_quote": EDUCATION_QUOTE}],
        },
        "tenures": [
            {
                "raw_org_name": "合成星湾市档案局",
                "title": "副局长",
                "start_text": "2017年2月",
                "end_text": "2020年3月",
                "source_quote": JOB,
            }
        ],
    }


def queue(client, raw=RAW):
    task = post(client, TASKS, {"input_raw_text": raw})
    assert process_next(client.app)
    return details(client, task)


def commit_url(task):
    return f"{TASKS}/{task['id']}/commit"


def region(client, name):
    return post(
        client, "/api/orgs", {"name": name, "node_type": "region", "region_level": "county"}
    )["id"]


@pytest.mark.parametrize("manual", [False, True], ids=["draft", "manual"])
def test_original_compact_education_reaches_archive(instance, offline, manual):
    draft = fixture_draft()
    draft["official"].update(
        gender="女",
        gender_quote="女",
        ethnicity="汉族",
        ethnicity_quote="汉族",
        hometown_text="兰岫市",
        hometown_quote="兰岫市人",
    )
    if not manual:
        draft["official"]["education"] = [
            {**ORIGINAL_EDUCATION, "source_quote": ORIGINAL_EDUCATION_QUOTE}
        ]
    seen = offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        home = post(
            client, "/api/orgs", {"name": "兰岫市", "node_type": "region", "region_level": "city"}
        )["id"]
        task = queue(client, ORIGINAL_PORTRAIT)
        assert task["status"] == "pending_review", task
        assert len(seen) == 1
        assert json.loads(seen[0].content)["messages"][1]["content"] == ORIGINAL_PORTRAIT
        draft_review = task["draft"]
        official = draft_review["official"]
        assert official["hometown_region_id"] is None
        assert [node["id"] for node in draft_review["hometown_choices"]] == [home]
        official["hometown_region_id"] = home
        body = {"revision": task["revision"], "decision": "new", "official": official}
        if manual:
            assert official["education"] == []
            official["education"] = [ORIGINAL_EDUCATION]
            body["profile_evidence"] = {
                **draft_review["profile_evidence"],
                "education_quotes": [ORIGINAL_EDUCATION_QUOTE],
            }
        else:
            assert draft_review["profile_evidence"]["education_quotes"] == [
                ORIGINAL_EDUCATION_QUOTE
            ]
            assert {key: official["education"][0][key] for key in ORIGINAL_EDUCATION} == (
                ORIGINAL_EDUCATION
            )
        saved = post(client, commit_url(task), body)
        assert saved["status"] == "committed"
        archive = client.get("/api/officials/" + saved["official_id"]).json()
        assert archive["gender"] == "女"
        assert archive["ethnicity"] == "汉族"
        assert archive["hometown_region_id"] == home
        assert archive["education"] == [
            {**ORIGINAL_EDUCATION, "start_year": None, "end_year": None}
        ]
        assert len(archive["tenures"]) == 2
        assert {row["title"]: row["raw_org_name"] for row in archive["tenures"]} == {
            "联络科科长": "兰岫市委办",
            "副局长": "兰岫市档案局",
        }
        assert {
            (
                row["title"],
                row["start_ym"],
                row["end_ym"],
                row["start_precision"],
                row["end_precision"],
            )
            for row in archive["tenures"]
        } == {
            ("联络科科长", 201401, 201612, "year", "year"),
            ("副局长", 201702, 202003, "month", "month"),
        }


@pytest.mark.parametrize(
    ("source_phrase", "quote", "education"),
    [
        (ORIGINAL_EDUCATION_QUOTE + "在读", ORIGINAL_EDUCATION_QUOTE, ORIGINAL_EDUCATION),
        (ORIGINAL_EDUCATION_QUOTE + "，尚未毕业", ORIGINAL_EDUCATION_QUOTE, ORIGINAL_EDUCATION),
        ("攻读" + ORIGINAL_EDUCATION_QUOTE, ORIGINAL_EDUCATION_QUOTE, ORIGINAL_EDUCATION),
        ("兰岫学院中国历史专业本科", "兰岫学院中国历史专业本科", ORIGINAL_EDUCATION),
        (
            ORIGINAL_EDUCATION_QUOTE,
            ORIGINAL_EDUCATION_QUOTE,
            {**ORIGINAL_EDUCATION, "school": "兰岫", "major": "学院历史"},
        ),
        (
            ORIGINAL_EDUCATION_QUOTE,
            ORIGINAL_EDUCATION_QUOTE,
            {**ORIGINAL_EDUCATION, "degree": "学士"},
        ),
        (
            ORIGINAL_EDUCATION_QUOTE,
            ORIGINAL_EDUCATION_QUOTE,
            {**ORIGINAL_EDUCATION, "start_year": 2010},
        ),
    ],
    ids=[
        "clipped-ending",
        "unfinished-after-comma",
        "clipped-opening",
        "different-major",
        "incomplete-school-name",
        "no-degree-inference",
        "no-year-inference",
    ],
)
def test_compact_education_requires_the_complete_explicit_phrase(
    instance, offline, source_phrase, quote, education
):
    raw = ORIGINAL_PORTRAIT.replace(ORIGINAL_EDUCATION_QUOTE, source_phrase)
    draft = fixture_draft()
    offline(
        lambda _: reply(
            {
                **draft,
                "official": {
                    **draft["official"],
                    "education": [{**education, "source_quote": quote}],
                },
            }
        )
    )
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        assert queue(client, raw)["status"] == "failed"
        offline(lambda _: reply(draft))
        task = queue(client, raw)
        body = {
            "revision": task["revision"],
            "decision": "new",
            "official": {"name": draft["official"]["name"], "education": [education]},
            "profile_evidence": {"education_quotes": [quote]},
        }
        rejected = client.post(commit_url(task), json=body)
        assert rejected.status_code == 422
        assert "教育资料" in rejected.json()["detail"]
        assert client.get("/api/officials").json()["items"] == []


def test_extracted_public_portrait_is_reviewable_and_reaches_new_archive(instance, offline):
    seen = offline(lambda _: reply(draft_with_portrait()))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        home = region(client, HOME + "县")
        same_name = region(client, HOME + "区")
        other = region(client, "合成松谷县")
        office = post(client, "/api/orgs", {"name": HOME, "node_type": "org"})["id"]
        task = queue(client)
        assert task["status"] == "pending_review", task
        assert len(seen) == 1
        assert json.loads(seen[0].read())["messages"][1] == {"role": "user", "content": RAW}
        assert home not in seen[0].content.decode()
        draft = task["draft"]
        profile = draft["official"]
        assert profile["gender"] == "女"
        assert profile["ethnicity"] == "满族"
        assert profile["hometown_region_id"] is None
        assert {k: profile["education"][0][k] for k in EDUCATION} == EDUCATION
        assert draft["profile_evidence"] == EVIDENCE
        assert {node["id"] for node in draft["hometown_choices"]} == {home, same_name}
        body = {"revision": task["revision"], "decision": "new", "official": profile}
        for invalid, status in ((other, 422), ("missing-region", 404), (office, 404)):
            profile["hometown_region_id"] = invalid
            assert client.post(commit_url(task), json=body).status_code == status
            assert details(client, task)["status"] == "pending_review"
            assert client.get("/api/officials").json()["items"] == []
        profile["hometown_region_id"] = home
        receipt = post(client, commit_url(task), body)
        assert post(client, commit_url(task), body) == receipt
        assert (
            client.post(
                commit_url(task), json={**body, "official": {**profile, "gender": "男"}}
            ).status_code
            == 409
        )
        archive = client.get("/api/officials/" + receipt["official_id"]).json()
        assert archive["gender"] == "女"
        assert archive["ethnicity"] == "满族"
        assert archive["hometown_region_id"] == home
        assert {k: archive["education"][0][k] for k in EDUCATION} == EDUCATION
        assert [row["title"] for row in archive["tenures"]] == ["副局长"]


def test_manual_portrait_merge_requires_original_values_and_retains_existing_data(
    instance, offline
):
    draft = draft_with_portrait()
    draft["official"] = {"name": NAME, "name_quote": NAME}
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        existing = post(
            client,
            "/api/officials",
            {
                "name": NAME,
                "gender": "男",
                "ethnicity": "汉族",
                "education": [{"school": "合成远帆大学"}],
                "tags": ["保留标签"],
            },
        )
        path = "/api/officials/" + existing["id"]
        home = region(client, HOME + "县")
        old_home = region(client, "合成松谷县")
        assert client.patch(path, json={"hometown_region_id": old_home}).is_success
        original = client.get(path).json()
        task = queue(client)
        base = {"revision": task["revision"], "official_id": existing["id"], "decision": "merge"}
        legacy_body = {
            **base,
            "official": {"name": NAME, "birth_ym": None, "current_status": None},
        }
        receipt = post(client, commit_url(task), legacy_body)
        legacy_signature = sha256(
            json.dumps(legacy_body, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest()
        with sqlite3.connect(instance.path) as conn:
            conn.execute(
                "UPDATE ingestion_tasks SET commit_signature=? WHERE id=?",
                (legacy_signature, task["id"]),
            )
        assert post(client, commit_url(task), legacy_body) == receipt
        profile_fields = ("gender", "ethnicity", "hometown_region_id", "education", "tags")
        archive = client.get(path).json()
        assert {k: archive[k] for k in profile_fields} == {k: original[k] for k in profile_fields}

        task = queue(client)
        match = task["draft"]["matches"][0]
        assert {k: match[k] for k in profile_fields[:-1]} == {
            k: original[k] for k in profile_fields[:-1]
        }
        assert "tags" not in match
        body = {
            **base,
            "revision": task["revision"],
            "official": {
                "name": NAME,
                "gender": "女",
                "ethnicity": "满族",
                "hometown_region_id": home,
                "education": [EDUCATION],
            },
            "profile_evidence": EVIDENCE,
            "expected_profile": {k: original[k] for k in profile_fields[:-1]},
        }
        assert client.patch(path, json={"gender": None}).is_success
        assert client.post(commit_url(task), json=body).status_code == 409
        conflicting = client.get(path).json()
        assert conflicting["gender"] is None
        assert conflicting["education"] == original["education"]
        body["expected_profile"]["gender"] = None
        receipt = post(client, commit_url(task), body)
        assert receipt["official_id"] == existing["id"]
        archive = client.get(path).json()
        assert archive["gender"] == "女"
        assert archive["ethnicity"] == "满族"
        assert archive["hometown_region_id"] == home
        assert archive["education"][0] == original["education"][0]
        assert {k: archive["education"][1][k] for k in EDUCATION} == EDUCATION
        assert archive["tags"] == ["保留标签"]


def test_manual_portrait_rejects_a_grade_guessed_from_training(instance, offline):
    draft = draft_with_portrait()
    draft["official"] = {"name": NAME, "name_quote": NAME}
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        training = "在合成晨星大学参加公共管理培训"
        task = queue(client, RAW + training + "。")
        body = {
            "revision": task["revision"],
            "decision": "new",
            "official": {"name": NAME, "education": [EDUCATION]},
            "profile_evidence": {"education_quotes": [training]},
        }
        assert client.post(commit_url(task), json=body).status_code == 422
        assert client.get("/api/officials").json()["items"] == []
        body["profile_evidence"]["education_quotes"] = [EDUCATION_QUOTE]
        assert post(client, commit_url(task), body)["status"] == "committed"


@pytest.mark.parametrize(
    ("quote", "invalid_quote", "wrong", "correct"),
    [
        (
            "毕业于合成晨星大学附属中学",
            "毕业于合成晨星大学",
            {"school": "合成晨星大学"},
            {"school": "合成晨星大学附属中学"},
        ),
        (
            "合成晨星大学附属中学毕业",
            "合成晨星大学附属中学毕业",
            {"school": "合成晨星大学"},
            {"school": "合成晨星大学附属中学"},
        ),
        (
            "2018年毕业于合成晨星大学",
            "2018年毕业于合成晨星大学",
            {"school": "合成晨星大学", "start_year": 2018},
            {"school": "合成晨星大学", "end_year": 2018},
        ),
        (
            "2018年从合成晨星大学毕业",
            "2018年从合成晨星大学毕业",
            {"school": "合成晨星大学", "start_year": 2018},
            {"school": "合成晨星大学", "end_year": 2018},
        ),
        (
            "2009年入读合成晨星大学，2018年毕业",
            "2009年入读合成晨星大学，2018年毕业",
            {"school": "合成晨星大学", "start_year": 2018},
            {"school": "合成晨星大学", "start_year": 2009, "end_year": 2018},
        ),
        (
            "2010年至2014年在合成晨星大学公共管理专业学习",
            "2010年至2014年在合成晨星大学公共管理专业学习",
            {"school": "合成晨星大学", "end_year": 2010},
            {"school": "合成晨星大学", "start_year": 2010, "end_year": 2014},
        ),
    ],
)
def test_education_requires_the_named_school_and_direction_of_years(
    instance, offline, quote, invalid_quote, wrong, correct
):
    draft = draft_with_portrait()
    draft["official"] = {"name": NAME, "name_quote": NAME}
    invalid_draft = {
        **draft,
        "official": {**draft["official"], "education": [{**wrong, "source_quote": invalid_quote}]},
    }
    corrected_draft = {
        **draft,
        "official": {**draft["official"], "education": [{**correct, "source_quote": quote}]},
    }
    raw = f"{NAME}。{quote}。{JOB}。"
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        task = queue(client, raw)
        body = {
            "revision": task["revision"],
            "decision": "new",
            "official": {"name": NAME, "education": [wrong]},
            "profile_evidence": {"education_quotes": [invalid_quote]},
        }
        assert client.post(commit_url(task), json=body).status_code == 422
        assert client.get("/api/officials").json()["items"] == []
        body["official"]["education"] = [correct]
        body["profile_evidence"]["education_quotes"] = [quote]
        receipt = post(client, commit_url(task), body)
        archive = client.get("/api/officials/" + receipt["official_id"]).json()
        assert {key: archive["education"][0][key] for key in correct} == correct

        offline(lambda _: reply(invalid_draft))
        assert queue(client, raw)["status"] == "failed"
        offline(lambda _: reply(corrected_draft))
        rechecked = queue(client, raw)
        assert rechecked["status"] == "pending_review"
        assert {
            key: rechecked["draft"]["official"]["education"][0][key] for key in correct
        } == correct


@pytest.mark.parametrize("qualified", [True, False])
def test_hometown_short_path_keeps_province_scope_and_requires_selection(
    instance, offline, qualified
):
    draft = draft_with_portrait()
    hometown = "合成柳湾合成鹤汀" if qualified else "合成鹤汀"
    quote = "籍贯：" + hometown
    raw = RAW.replace(HOME_QUOTE, quote)
    draft["official"].update(hometown_text=hometown, hometown_quote=quote)
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        east, west = [
            post(
                client,
                "/api/orgs",
                {
                    "node_type": "region",
                    "region_level": "province",
                    "name": name,
                },
            )["id"]
            for name in ("合成柳湾省", "合成竹海省")
        ]
        correct, other = [
            post(
                client,
                "/api/orgs",
                {
                    "node_type": "region",
                    "region_level": "city",
                    "name": "合成鹤汀市",
                    "parent_id": parent,
                },
            )["id"]
            for parent in (east, west)
        ]
        task = queue(client, raw)
        assert task["status"] == "pending_review"
        profile = task["draft"]["official"]
        assert profile["hometown_region_id"] is None
        candidates = {row["id"] for row in task["draft"]["hometown_choices"]}
        body = {"revision": task["revision"], "decision": "new", "official": profile}
        if qualified:
            profile["hometown_region_id"] = other
            assert client.post(commit_url(task), json=body).status_code == 422
            assert client.get("/api/officials").json()["items"] == []
            profile["hometown_region_id"] = correct
        saved = post(client, commit_url(task), body)
        assert candidates == ({correct} if qualified else {correct, other})
        archive = client.get("/api/officials/" + saved["official_id"]).json()
        assert archive["hometown_region_id"] == (correct if qualified else None)


@pytest.mark.parametrize(
    "unsupported",
    ["birthplace", "training", "hometown_id", "gender", "degree", "degree_in_progress"],
)
def test_unsupported_model_portrait_does_not_reach_review_as_facts(instance, offline, unsupported):
    draft = draft_with_portrait()
    raw = RAW
    profile = draft["official"]
    if unsupported == "birthplace":
        raw = raw.replace(HOME_QUOTE, "出生于" + HOME)
        profile["hometown_quote"] = "出生于" + HOME
    elif unsupported == "training":
        quote = "在合成晨星大学参加公共管理培训"
        raw = raw.replace(EDUCATION_QUOTE, quote)
        profile["education"][0].update(source_quote=quote, degree=None)
    elif unsupported == "hometown_id":
        profile["hometown_region_id"] = "untrusted"
    elif unsupported == "gender":
        profile.update(gender="男", gender_quote="男")
    elif unsupported == "degree_in_progress":
        quote = "就读于合成晨星大学公共管理专业，正在攻读硕士学位"
        raw = raw.replace(EDUCATION_QUOTE, quote)
        profile["education"][0]["source_quote"] = quote
    else:
        profile["education"][0]["degree"] = "博士"
    offline(lambda _: reply(draft))
    with instance.client() as client:
        assert instance.login(client).is_success
        setup_model(client)
        assert queue(client, raw)["status"] == "failed"
