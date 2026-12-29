from datetime import UTC, datetime
from typing import Annotated, Literal
from unicodedata import category
from uuid import uuid4

from fastapi import HTTPException
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


def normalize_short_name(value: str) -> str:
    """保留名称标点，折叠内部空白并移除 BOM 和非空白控制字符。"""
    return " ".join(
        "".join(
            char
            for char in value
            if char != "\ufeff" and (category(char) != "Cc" or char in "\t\n\v\f\r\u0085")
        ).split()
    )


def normalize_short_names(values: list[str]) -> list[str]:
    return list(dict.fromkeys(name for value in values if (name := normalize_short_name(value))))


def prepare_names(value: object) -> object:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return normalize_short_names(value)
    return value


def prepare_short_name(value: object) -> object:
    return normalize_short_name(value) if isinstance(value, str) else value


ShortName = Annotated[Name, BeforeValidator(prepare_short_name)]
Text = Annotated[str, StringConstraints(max_length=100_000)]
Rank = Annotated[int, Field(ge=0, le=11)]
NAME_LIST_LIMIT = 100
Names = Annotated[list[Name], Field(max_length=NAME_LIST_LIMIT), BeforeValidator(prepare_names)]
SHORT_NAME_FIELDS = {"aliases", "tags", "topics"}
Precision = Literal["month", "year", "unknown"]
Status = Literal["active", "retired", "transferred", "investigated", "deceased", "unknown"]
RegionLevel = Literal["country", "province", "city", "county"]
SourceType = Literal["wikipedia", "baidu_baike", "manual_paste", "file_upload"]
RelationType = Literal[
    "secretary",
    "superior_subordinate",
    "colleague_team",
    "relative",
    "mentor",
    "classmate",
    "hometown",
    "close_friend",
    "introducer",
    "other",
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class OrgInput(Input):
    name: Name
    node_type: Literal["region", "org", "leadership_body", "school", "soe_or_other"]
    parent_id: Name | None = None
    region_id: Name | None = None
    region_level: RegionLevel | None = None
    admin_level: Rank = 0
    org_category: Literal[
        "party_committee",
        "government",
        "hub_office",
        "org_dept",
        "discipline",
        "politics_law",
        "finance_econ",
        "legislature_cppcc",
        "training",
        "other",
    ] = "other"
    lineage_group_id: Name | None = None
    aliases: Names = Field(default_factory=list)

    @model_validator(mode="after")
    def check_region(self):
        if (self.node_type == "region") != (self.region_level is not None):
            raise ValueError("请为行政区划设置层级")
        return self


class MergeInput(Input):
    target_id: Name


class Education(Input):
    school: Name
    major: Name | None = None
    start_year: Annotated[int, Field(ge=1000, le=9999)] | None = None
    end_year: Annotated[int, Field(ge=1000, le=9999)] | None = None
    degree: Name | None = None

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_year and self.end_year and self.start_year > self.end_year:
            raise ValueError("教育经历结束年份早于开始年份")
        return self


class OfficialInput(Input):
    name: Name
    aliases: Names = Field(default_factory=list)
    gender: Name | None = None
    birth_ym: int | None = None
    birth_precision: Precision | None = None
    ethnicity: Name | None = None
    hometown_region_id: Name | None = None
    education: Annotated[list[Education], Field(max_length=100)] = Field(default_factory=list)
    current_status: Status = "unknown"
    current_title: Name | None = None


class ResearchInput(Input):
    family_notes: Text | None = None
    business_notes: Text | None = None
    tags: Names = Field(default_factory=list)
    topics: Names = Field(default_factory=list)


class ResearchPreconditions(Input):
    tags: Names | None = None
    topics: Names | None = None
    family_notes: Text | None = None
    business_notes: Text | None = None


class ArchiveInput(Input):
    source_type: SourceType = "manual_paste"
    source_url: Annotated[str, StringConstraints(max_length=2048)] | None = None
    external_id: Name | None = None
    raw_text: Annotated[str, StringConstraints(min_length=1, max_length=500_000)]
    source_note: Text | None = None


class TenureInput(Input):
    tenure_group_id: Name | None = None
    record_kind: Literal["employment", "education", "training"] = "employment"
    start_ym: int | None = None
    end_ym: int | None = None
    date_precision: Precision | None = None
    start_precision: Precision | None = None
    end_precision: Precision | None = None
    is_current: bool = False
    raw_date_text: Name | None = None
    raw_org_name: Name | None = None
    org_node_id: Name | None = None
    title: Name
    rank_level: Rank = 0
    role_type: Literal[
        "top_leader",
        "deputy_leader",
        "committee_member",
        "secretary",
        "hub_staff",
        "dept_head",
        "staff",
        "student",
        "other",
    ] = "other"
    explicit_principal_name: Name | None = None
    is_concurrent: bool = False
    is_acting: bool = False
    source_quote: Text | None = None
    source_doc_id: Name | None = None


class GroupInput(Input):
    label: Name | None = None
    rank_override: Rank | None = None
    tenure_ids: Annotated[list[Name], Field(min_length=1, max_length=500)]


class NoteInput(Input):
    content_md: Annotated[str, StringConstraints(min_length=1, max_length=100_000)]

    @model_validator(mode="after")
    def check_nonblank(self):
        if not self.content_md.strip():
            raise ValueError("研判笔记不能为空")
        return self


class ManualInput(Input):
    official_a_id: Name
    official_b_id: Name
    relation_type: RelationType = "other"
    direction: Literal["a_to_b", "b_to_a", "undirected"] = "undirected"
    status: Literal["confirmed", "high_suspect", "to_verify", "excluded"] = "to_verify"
    note: Text | None = None


def parse[T: Input](model: type[T], values: dict) -> T:
    try:
        return model.model_validate(values)
    except ValidationError:
        raise HTTPException(422, "输入内容格式不正确") from None


def new_id() -> str:
    return str(uuid4())


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def current_month() -> int:
    date = datetime.now(UTC)
    return date.year * 100 + date.month


def month_index(ym: int) -> int:
    year, month = divmod(ym, 100)
    if not (1000 <= year <= 9999 and 1 <= month <= 12):
        raise HTTPException(422, "请输入有效年月")
    return year * 12 + month - 1


def normalize_month(
    value: int | None,
    precision: Precision | None,
    *,
    last: int,
) -> tuple[int | None, Precision]:
    if value is None:
        return None, "unknown"
    if precision == "unknown":
        raise HTTPException(422, "已填写日期需要明确精度")
    if precision is None:
        precision = "year" if 1000 <= value <= 9999 or value % 100 == 0 else "month"
    if precision == "year":
        if not 1000 <= value <= 9999:
            year, month = divmod(value, 100)
            if month:
                month_index(value)
            value = year
        value = value * 100 + last
    month_index(value)
    return value, precision
