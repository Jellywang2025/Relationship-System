"""真实 ASGI 应用，浏览器测试仅替换已知合成模型的最终 HTTP 传输。"""

import json
import os
from time import perf_counter

import httpx

from backend.bootstrap import initialize_store
from backend.main import create_server_app
from scripts.performance_records import seed_database

TEXT = (
    "贺澄仪，1971年8月生，青岚澄屿人。\n\n"
    "2011年至2013年任澄屿市委办综合科科长；"
    "2013年5月至2016年9月任澄屿市委办副主任；"
    "2016年9月至2020年4月任白岚县委书记；"
    "2020年4月至今任临杉市政府常务副市长。\n"
    "2009年1月至2010年12月任澄屿档案局档案员。"
)
RESPONSE = {
    "official": {
        "name": "贺澄仪",
        "name_quote": "贺澄仪",
        "birth_text": "1971年8月",
        "birth_quote": "1971年8月生",
    },
    "tenures": [
        {
            "raw_org_name": "澄屿市委办",
            "title": "综合科科长",
            "start_text": "2011年",
            "end_text": "2013年",
            "source_quote": "2011年至2013年任澄屿市委办综合科科长",
        },
        {
            "raw_org_name": "澄屿市委办",
            "title": "副主任",
            "start_text": "2013年5月",
            "end_text": "2016年9月",
            "source_quote": "2013年5月至2016年9月任澄屿市委办副主任",
        },
        {
            "raw_org_name": "白岚县委",
            "title": "书记",
            "start_text": "2016年9月",
            "end_text": "2020年4月",
            "source_quote": "2016年9月至2020年4月任白岚县委书记",
        },
        {
            "raw_org_name": "临杉市政府",
            "title": "常务副市长",
            "start_text": "2020年4月",
            "end_text": "至今",
            "source_quote": "2020年4月至今任临杉市政府常务副市长",
        },
    ],
}


def exploration_variant(text: str) -> str:
    for original, replacement in (
        ("贺澄仪", "周谨宁"),
        ("澄屿", "洛汀"),
        ("青岚", "栖云"),
        ("临杉", "临浦"),
        ("白岚", "白沙"),
    ):
        text = text.replace(original, replacement)
    return text


OLD_RANGE = "2013年5月至2016年9月任洛汀市委办副主任"
EXPLORATION_RANGE = "2014年1月至2016年8月任洛汀市委办副主任"
EXPLORATION_TEXT = exploration_variant(TEXT).replace(OLD_RANGE, EXPLORATION_RANGE)
EXPLORATION_RESPONSE = json.loads(exploration_variant(json.dumps(RESPONSE, ensure_ascii=False)))
EXPLORATION_RESPONSE["tenures"][1].update(
    start_text="2014年1月", end_text="2016年8月", source_quote=EXPLORATION_RANGE
)
SECOND_TEXT = "周谨宁，1998年1月至1999年12月任栖云省地方志馆档案员。"
SECOND_RESPONSE = {
    "official": {"name": "周谨宁", "name_quote": "周谨宁"},
    "tenures": [
        {
            "raw_org_name": "栖云省地方志馆",
            "title": "档案员",
            "start_text": "1998年1月",
            "end_text": "1999年12月",
            "source_quote": "1998年1月至1999年12月任栖云省地方志馆档案员",
        }
    ],
}
PORTRAIT_STUDY = "毕业于合成听澜大学档案学专业，获本科学历"
PORTRAIT_JOB = "2018年1月至2021年6月任合成晴岫市档案馆副馆长"
PORTRAIT_TEXT = f"许汀遥，女，侗族，合成桐屿县人。{PORTRAIT_STUDY}。{PORTRAIT_JOB}。"
PORTRAIT_RESPONSE = {
    "official": {
        "name": "许汀遥",
        "name_quote": "许汀遥",
        "gender": "女",
        "gender_quote": "女",
        "ethnicity": "侗族",
        "ethnicity_quote": "侗族",
        "hometown_text": "合成桐屿县",
        "hometown_quote": "合成桐屿县人",
        "education": [
            {
                "school": "合成听澜大学",
                "major": "档案学",
                "degree": "本科",
                "source_quote": PORTRAIT_STUDY,
            }
        ],
    },
    "tenures": [
        {
            "raw_org_name": "合成晴岫市档案馆",
            "title": "副馆长",
            "start_text": "2018年1月",
            "end_text": "2021年6月",
            "source_quote": PORTRAIT_JOB,
        }
    ],
}


def offline_send(_transport, request: httpx.Request) -> httpx.Response:
    if request.url != httpx.URL("https://model.example.test/v1/chat/completions"):
        raise httpx.ConnectError("浏览器测试仅允许合成模型响应")
    raw = json.loads(request.content)["messages"][1]["content"]
    if raw == TEXT:
        draft = RESPONSE
    elif raw == EXPLORATION_TEXT:
        draft = EXPLORATION_RESPONSE
    elif raw == SECOND_TEXT:
        draft = SECOND_RESPONSE
    elif raw == PORTRAIT_TEXT:
        draft = PORTRAIT_RESPONSE
    elif raw in {"陆绮湉。", "顾清沅。"}:
        name = raw.removesuffix("。")
        draft = {"official": {"name": name, "name_quote": name}, "tenures": []}
    else:
        raise httpx.ConnectError("合成模型没有对应文本")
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


def create_app():
    httpx.HTTPTransport.handle_request = offline_send
    app = create_server_app()
    if os.getenv("APP_E2E_SCALE") == "1":
        started = perf_counter()
        database = app.state.database
        if database.path.exists():
            raise RuntimeError("规模走查只允许写入新建的隔离测试库")
        initialize_store(database, app.state.config)
        seed_database()
        print(f"E2E scale fixture ready in {perf_counter() - started:.1f}s", flush=True)
    return app
