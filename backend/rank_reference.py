"""以机构类别和任职文字给出可复核的岗位级别建议。"""

import json
import re
from pathlib import Path

from backend.records_models import normalize_short_name

DEFAULT_RANK_REFERENCE = Path(__file__).with_suffix(".json").read_text(encoding="utf-8").strip()
DEFAULT_POLICY = json.loads(DEFAULT_RANK_REFERENCE)
LEGACY_REFERENCE = (
    "11 正国级；10 副国级；9 正省部级；8 副省部级；7 正厅局级；"
    "6 副厅局级；5 正县处级；4 副县处级；3 正乡科级；2 副乡科级；1 科员；0 未知。"
)
RANK_NAMES = {
    **{name: int(level) for level, name in DEFAULT_POLICY["rank_labels"].items() if level != "0"},
    "正科级": 3,
    "副科级": 2,
    "正处级": 5,
    "副处级": 4,
    "正厅级": 7,
    "副厅级": 6,
}
EXPLICIT_RANK = r"[（(](?:职级[：:]?)?(" + "|".join(RANK_NAMES) + r")[）)]"
APPOINTMENT_BOUNDARY = (
    r"(?:^|[\s、，,。；;：:]|\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?|"
    r"任命[^\n、，,。；;：:]{0,24}为|任|担任|出任|当选为|在|到)\s*"
)
SHARED_TITLE_PREFIX = re.compile(
    r"^(?:[省市州县区旗]委|[乡镇]党委|[省市县区乡镇]政府|人大常委会|政协)"
)
TEMPORARY = re.compile(
    r"挂职|借调|代理|代行|暂代|代任|临时|主持工作|代(?:[省市县区乡镇部厅局处科]长|书记|主任|主席|秘书长)"
)
TEMPORARY_LINK = re.compile(r"(?:挂职|借调)(?:锻炼|工作)?(?:期间)?$")
TEMPORARY_ENDED = re.compile(
    r"(?<!未)(?<!没)(?<!没有)(?<!未能)(?:结束|完成)(?:了)?"
    r"(?:为期[一二两三四五六七八九十百\d]+(?:年|个月|月|周|天)的)?"
    r"(?:挂职|借调)(?:锻炼|工作)?|"
    r"(?:挂职|借调)(?:锻炼|工作)?(?:期满|结束|完毕)"
)
NON_STANDARD = re.compile(
    r"大学|学院|党校|学校|医院|公司|集团|企业|联席会议|领导小组|筹备|临时|"
    r"开发区|经开区|高新区|示范区|试验区|新区|园区|派驻|派出"
)
CITY_EXCEPTIONS = re.compile(r"县级(?=市|行政区|建制|区划)|直辖市|副省级|计划单列|省直管")
CITY_ANNOTATION = re.compile(r"市[（(](地级市|县级市|副省级市|直辖市)[）)]")
LOCALITY = re.compile(
    r"[\u3400-\u9fff]{1,24}?(自治区|自治州|自治县|省|市|县|区|旗|乡|镇)"
    r"(?:[（(](地级市|县级市|副省级市|直辖市)[）)])?(.*)"
)
PARTY_PREFIX = re.compile(r"^(中国共产党|中共)")
CPPCC_PREFIX = re.compile(r"^(中国人民政治协商会议|政协)")
CENTRAL_MINISTRY = re.compile(r"中华人民共和国[\u3400-\u9fff]{2,16}部")
DEPARTMENT = re.compile(
    r"教育|财政|审计|民政|司法|商务|交通运输|农业农村|文化和旅游|水利|自然资源|"
    r"住房和城乡建设|生态环境|应急管理|市场监督管理|统计|档案|工业和信息化|"
    r"人力资源和社会保障|退役军人事务|林业和草原|信访|科技|科学技术"
)
INNER_OFFICE_TITLE = re.compile(r"[\u3400-\u9fff]{1,12}处(副?处长)")
INNER_POST = re.compile(r"(?:(?P<unit>[\u3400-\u9fff]+[处科]))?(?P<deputy>副?)(?P<level>[处科])长")
CONFIRMED_BODY_TITLES = (
    (re.compile(r"局$"), DEFAULT_POLICY["positions"]["局"]),
    (re.compile(r"(?<!办公)厅$"), DEFAULT_POLICY["positions"]["厅"]),
    (re.compile(r"办公厅$|办公室$"), DEFAULT_POLICY["positions"]["办公室"]),
    (re.compile(r"党委$|[省市州县区旗乡镇]委$"), DEFAULT_POLICY["positions"]["党委"]),
    (re.compile(r"处$"), {"principal": ["处长"], "deputy": ["副处长"]}),
    (re.compile(r"科$"), {"principal": ["科长"], "deputy": ["副科长"]}),
)
SCOPE_BY_DIVISION = {
    "省": "省级",
    "自治区": "省级",
    "市": "地级",
    "自治州": "地级",
    "县": "县级",
    "自治县": "县级",
    "区": "县级",
    "旗": "县级",
    "乡": "乡级",
    "镇": "乡级",
}
GOVERNMENT_BY_DIVISION = {
    "省": "省政府",
    "自治区": "自治区政府",
    "市": "市政府",
    "县": "县政府",
    "自治县": "县政府",
    "区": "区政府",
    "乡": "乡政府",
    "镇": "镇政府",
}
CITY_SCOPES = {"地级市": "地级", "县级市": "县级", "副省级市": "副省级市", "直辖市": "直辖市"}
OFFICES = {
    prefix + suffix
    for prefix in ("政府", "人民政府", "委", "委员会")
    for suffix in ("办公厅", "办公室", "办")
}
CONFIRMED_POSITIONS = {
    key: sorted(
        {
            title
            for positions in DEFAULT_POLICY["positions"].values()
            for title in positions[key]
            if title != "常委"
        }
    )
    for key in ("principal", "deputy")
}


def effective_rank_reference(reference: str) -> str:
    return DEFAULT_RANK_REFERENCE if reference.strip() == LEGACY_REFERENCE else reference


def read_reference(reference: str) -> dict:
    try:
        content = json.loads(effective_rank_reference(reference))
    except (ValueError, RecursionError):
        return {}
    return content if isinstance(content, dict) else {}


def reference_organizations(reference: dict, raw_name: str) -> list[dict]:
    catalog = reference.get("organizations")
    if not isinstance(catalog, list) or not raw_name:
        return []
    matches = []
    raw = normalize_short_name(raw_name)
    for entry in catalog:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            continue
        aliases = entry.get("aliases")
        names = [entry["name"], *(aliases if isinstance(aliases, list) else [])]
        if raw in {normalize_short_name(name) for name in names if isinstance(name, str)}:
            matches.append(entry)
    return matches


def rank_value(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 11 else None


def explicit_ranks(title: str, quote: str, raw_name: str) -> set[int]:
    in_title = re.findall(EXPLICIT_RANK, title)
    # 同一段原文可有多个同名职务。带单位的引文须定位到该单位的职务。
    anchor = APPOINTMENT_BOUNDARY
    if raw_name:
        anchor += re.escape(raw_name) + r"\s*(?:的|任|担任|当选为)?\s*"
    title_pattern = re.escape(title)
    institution = institution_class(raw_name, "", "")
    if (prefix := SHARED_TITLE_PREFIX.match(title)) and (
        raw_name.endswith(prefix[0]) or (institution and institution[3] == prefix[0])
    ):
        remainder = title[prefix.end() :]
        if remainder:
            title_pattern = rf"(?:{title_pattern}|{re.escape(remainder)})"
    in_quote = re.findall(anchor + title_pattern + r"\s*" + EXPLICIT_RANK, quote)
    return {RANK_NAMES[name] for name in (*in_title, *in_quote)}


def temporary_appointment(row: dict, action: str | None) -> bool:
    title = row["title"]
    if row.get("is_acting") or TEMPORARY.search(f"{action or ''} {title}"):
        return True
    raw = row.get("raw_org_name") or ""
    destination = r"(?:借调|挂职)(?:到|至|于)\s*" + re.escape(raw) + "$"
    appointment = r"^(?:期间)?(?:任|担任)\s*"
    short_appointment = appointment + re.escape(title) + r"(?![\u3400-\u9fff])"
    for sentence in re.split(r"[。；;\n]", row.get("source_quote") or ""):
        previous = ""
        for clause in re.split(r"[，,]", sentence):
            clause = TEMPORARY_ENDED.sub("", clause).strip()
            full_appointment = raw in clause and title in clause
            if full_appointment and TEMPORARY.search(clause):
                return True
            if re.match(appointment, clause):
                if full_appointment and TEMPORARY_LINK.search(previous):
                    return True
                if (
                    raw
                    and re.search(destination, previous)
                    and (full_appointment or re.match(short_appointment, clause))
                ):
                    return True
            previous = clause
    return False


def institution_class(name: str, raw_name: str, quote: str) -> tuple[str, str, str, str] | None:
    """返回行政辖区、机构类别、机构层级键和可去除的职务前缀。"""
    if CENTRAL_MINISTRY.fullmatch(name):
        return "中央", "部", "department", ""
    party_name = PARTY_PREFIX.sub("", name)
    local_name = CPPCC_PREFIX.sub("", party_name)
    match = LOCALITY.fullmatch(local_name)
    if not match:
        return None
    division, city_kind, body = match.groups()
    if city_kind and division != "市":
        return None
    if division == "市":
        kinds = set(CITY_ANNOTATION.findall(raw_name))
        if city_kind:
            kinds.add(city_kind)
        if len(kinds) > 1:
            return None
        city_kind = next(iter(kinds), None)
        exceptions = CITY_EXCEPTIONS.findall(f"{name} {raw_name} {quote}")
        if any(not (city_kind or "").startswith(hint) for hint in exceptions):
            return None
    scope = CITY_SCOPES[city_kind] if city_kind else SCOPE_BY_DIVISION[division]
    short = division[-1]
    if party_name != name:
        if body == "委员会":
            return scope, "党委", "leadership", short + "委"
        if body.startswith(("委员会", "委")) and body in OFFICES:
            return scope, "办公室", "office", ""
        return None
    if local_name != party_name:
        if body == "委员会":
            return scope, "政协", "leadership", "政协"
        return None
    if body == "委":
        return scope, "党委", "leadership", short + "委"
    if body in {"政府", "人民政府"} and division in GOVERNMENT_BY_DIVISION:
        return scope, GOVERNMENT_BY_DIVISION[division], "leadership", short + "政府"
    if body in {"人民代表大会常务委员会", "人大常委会"}:
        return scope, "人大常委会", "leadership", "人大常委会"
    if body == "政协":
        return scope, "政协", "leadership", "政协"
    if body in OFFICES and not body.startswith("委员会"):
        return scope, "办公室", "office", ""
    if body.endswith("厅") and scope == "省级" and DEPARTMENT.fullmatch(body[:-1]):
        return scope, "厅", "department", ""
    if body.endswith("局") and scope in {"地级", "县级"} and DEPARTMENT.fullmatch(body[:-1]):
        return scope, "局", "department", ""
    return None


def position_in_class(positions: object, title: str) -> int | None:
    if isinstance(positions, dict):
        for label, offset in (("principal", 0), ("deputy", 1)):
            titles = positions.get(label)
            if isinstance(titles, list) and title in titles:
                return offset
    return None


def confirmed_inner_rank(title: str, level: int) -> int:
    post = INNER_POST.fullmatch(title)
    if not post:
        return 0
    unit, deputy, kind = post.group("unit", "deputy", "level")
    minimum, principal = (7, 5) if kind == "处" else (5, 3)
    if level < minimum or (unit and not unit.endswith(kind)):
        return 0
    return principal - bool(deputy)


def policy_rank(row: dict, org: dict | None, reference: dict) -> int:
    raw_name = normalize_short_name(row.get("raw_org_name") or "")
    name = normalize_short_name(org["name"]) if org else raw_name
    if (
        org and org.get("node_type") in {"region", "school", "soe_or_other"}
    ) or NON_STANDARD.search(name):
        return 0
    institution = institution_class(name, raw_name, row.get("source_quote") or "")
    prefix = institution[3] if institution else ""
    title = normalize_short_name(row["title"]).removeprefix(prefix)
    if title.startswith("常务副"):
        title = title.removeprefix("常务")
    confirmed = rank_value(org.get("admin_level")) if org else None
    if org and not confirmed:
        # 已选择标准机构时，核准表只能补同一标准名称的缺失层级。
        catalog_levels = {
            level
            for entry in reference_organizations(reference, name)
            if normalize_short_name(entry["name"]) == name
            and (level := rank_value(entry.get("admin_level")))
        }
        if len(catalog_levels) > 1:
            return 0
        confirmed = next(iter(catalog_levels), None)
    if institution is None:
        if not confirmed:
            return 0
        for suffix, positions in CONFIRMED_BODY_TITLES:
            if suffix.search(name) and (offset := position_in_class(positions, title)) is not None:
                return confirmed - offset
        if row.get("role_type") in {"top_leader", "deputy_leader", "dept_head"}:
            # 无法识别单位类别时须有可核实的机构层级和明确的正副职文字。
            offset = position_in_class(CONFIRMED_POSITIONS, title)
            if offset is not None:
                return max(0, confirmed - offset)
        return confirmed_inner_rank(title, confirmed)
    scope, category, group, _ = institution
    if category == "厅" and (match := INNER_OFFICE_TITLE.fullmatch(title)):
        title = match[1]

    default_level = DEFAULT_POLICY["scope_levels"].get(scope, {}).get(group)
    if confirmed:
        offset = position_in_class(DEFAULT_POLICY["positions"][category], title)
        if offset is not None:
            return max(0, confirmed - offset)
        # 确证层级和常规设置冲突时，不沿用其内设岗位的通用建议。
        if confirmed != default_level:
            return confirmed_inner_rank(title, confirmed)

    inner_rank = confirmed_inner_rank(title, confirmed) if confirmed else 0
    levels = reference.get("scope_levels")
    categories = reference.get("positions")
    if not isinstance(levels, dict) or not isinstance(categories, dict):
        return inner_rank
    scope_levels = levels.get(scope)
    positions = categories.get(category)
    if not isinstance(scope_levels, dict) or not isinstance(positions, dict):
        return inner_rank
    level = rank_value(scope_levels.get(group))
    if not level:
        return inner_rank
    offset = position_in_class(positions, title)
    if offset is not None:
        return max(0, level - offset)
    other = positions.get("other")
    roles = other.get(scope) if isinstance(other, dict) else None
    configured = rank_value(roles.get(title)) if isinstance(roles, dict) else None
    return inner_rank if configured is None else configured


def rank_quote(row: dict) -> str | None:
    """同名岗位重复出现时，独立职级证据须属于预测日期上下文。"""
    # 抽取流程依赖设置中的定级配置，运行时复用同一套证据规则。
    from backend.ingestion_extract import activity_spans, appointment_mentions, dates_at_appointment

    quote = row.get("source_quote") or ""
    org, title = row.get("raw_org_name"), row["title"]
    mentions = [
        mention
        for _, fragment in activity_spans(quote)
        for mention in appointment_mentions(fragment, org, title)
    ]
    if len(mentions) <= 1 and quote.count(title) <= 1:
        return quote
    candidates = [
        mention.text
        for mention in mentions
        if dates_at_appointment(
            mention, row.get("start_ym"), row.get("end_ym"), row.get("is_current", False)
        )
    ]
    return candidates[0] if len(candidates) == 1 else None


def rank_suggestion(
    row: dict,
    org: dict | None,
    reference: str,
    *,
    action: str | None = None,
    ambiguous: bool = False,
) -> int:
    if row["record_kind"] != "employment":
        return 0
    title = row["title"]
    quote = rank_quote(row)
    explicit = explicit_ranks(title, quote or "", row.get("raw_org_name") or "")
    if explicit:
        return next(iter(explicit)) if len(explicit) == 1 else 0
    temporary = temporary_appointment(
        {**row, "source_quote": quote} if quote is not None else row, action
    )
    if ambiguous:
        return 0 if temporary else RANK_NAMES.get(title, 0)

    policy = read_reference(reference)
    ranks = policy.get("ranks")
    ranks = ranks if isinstance(ranks, dict) else policy
    if org is None:
        raw_roles = ranks.get(row.get("raw_org_name"))
        if isinstance(raw_roles, dict) and (rank := rank_value(raw_roles.get(title))) is not None:
            return rank if not temporary or TEMPORARY.search(title) else 0
        matches = reference_organizations(policy, row.get("raw_org_name") or "")
        if len(matches) > 1:
            return 0 if temporary else RANK_NAMES.get(title, 0)
        if matches:
            org = matches[0]
    name = org["name"] if org else row.get("raw_org_name")
    roles = ranks.get(name)
    if isinstance(roles, dict) and (rank := rank_value(roles.get(title))) is not None:
        # 临时岗位的核准表须匹配带临时标记的完整职务，不能继承正式岗位的定级。
        return rank if not temporary or TEMPORARY.search(title) else 0
    if temporary:
        return 0
    return RANK_NAMES.get(title) or policy_rank(row, org, policy)
