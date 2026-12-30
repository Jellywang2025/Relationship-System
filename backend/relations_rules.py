"""五类确定性推演。输入仅为已确认事实，所有月份均为闭区间。"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path
from typing import Any

from backend.relations_tenure import Period, year_month

CO_ORG = "CO_ORG_TEAM"
SECRETARY = "SECRETARY_AIDE"
CO_REGION = "CO_REGION"
FOLLOW = "FOLLOW_PROMOTION"
BACKGROUND = "BACKGROUND_LINK"
TIERS = {CO_ORG: 1, SECRETARY: 1, CO_REGION: 2, FOLLOW: 1, BACKGROUND: 3}
LEADERS = {"top_leader", "deputy_leader"}
CORE_TEAM = LEADERS | {"committee_member"}
FUZZY_NOTE = "年份精度擦边，请核实月份"
FUZZY_WEIGHT = 0.4
DATE_WORD = r"(?:[12]\d{3}(?:年(?:\d{1,2}月)?|[-./]\d{1,2})?|至今|迄今|今)"
SERVICE_DATES = (
    rf"(?:[，,]?\s*(?:曾于|于|自|从)?\s*{DATE_WORD}"
    rf"(?:\s*[至到—–－-]\s*{DATE_WORD})?(?:期间内|期间|起)?\s*[，,]?\s*)?"
)


@dataclass(frozen=True)
class Thresholds:
    team_months: int = 3
    aide_months: int = 6
    region_months: int = 6
    province_months: int = 12
    province_rank: int = 6
    transfer_window: int = 24
    promotion_window: int = 36


POLICY = Path(__file__).with_name("relations_policy.json").read_text(encoding="utf-8")
DEFAULTS = Thresholds(**json.loads(POLICY))


@dataclass(frozen=True, slots=True)
class Org:
    key: tuple[str, str]
    name: str
    kind: str
    category: str
    level: int
    region_level: str | None


@dataclass(frozen=True, slots=True)
class Job:
    id: str | None
    group_id: str | None
    kind: str
    period: Period | None
    org: Org | None
    region: Org | None
    city: Org | None
    system: Org | None
    title: str | None
    rank: int | None
    role: str
    start_precision: str
    end_precision: str
    concurrent: bool = False
    principal: str | None = None
    quote: str | None = None
    source_id: str | None = None
    source_url: str | None = None
    start: int | None = None
    current: bool = False


@dataclass(frozen=True, slots=True)
class Person:
    id: str
    names: tuple[str, ...]
    jobs: tuple[Job, ...]
    home: Org | None
    home_city: Org | None


@dataclass(frozen=True, slots=True)
class Segment:
    period: Period
    a: Job
    b: Job
    fuzzy: bool


def same(a: Org | None, b: Org | None) -> bool:
    return a is not None and b is not None and a.key == b.key


def matching_region(a: Job, b: Job) -> Org | None:
    if a.region and same(a.region, b.region):
        return a.region
    return a.city if same(a.city, b.city) else None


def overlaps(a: Job, b: Job) -> Segment | None:
    if not a.period or not b.period or not (period := a.period.intersect(b.period)):
        return None
    # 只有从不确定的起止边界推得的单年接合才降权。
    fuzzy = (
        period.months <= 12
        and period.start // 12 == period.end // 12
        and (
            (
                period.start == a.period.start
                and a.start_precision == "year"
                and period.end == b.period.end
            )
            or (
                period.start == b.period.start
                and b.start_precision == "year"
                and period.end == a.period.end
            )
            or (
                period.end == a.period.end
                and a.end_precision == "year"
                and period.start == b.period.start
            )
            or (
                period.end == b.period.end
                and b.end_precision == "year"
                and period.start == a.period.start
            )
        )
    )
    return Segment(period, a, b, fuzzy)


def distinct_periods(parts: Iterable[Segment], blocked: Iterable[Period] = ()) -> list[Segment]:
    """分段并集，同一目标的每个月只保留一组可定位的双方履历。"""
    ordered = sorted(
        parts,
        key=lambda s: (
            s.fuzzy,
            -((s.a.rank or 0) + (s.b.rank or 0)),
            s.period.start,
            s.period.end,
            s.a.id or "",
            s.b.id or "",
        ),
    )
    covered = list(blocked)
    result = []
    for part in ordered:
        pending = [part.period]
        for used in covered:
            remainder = []
            for period in pending:
                overlap = period.intersect(used)
                if overlap is None:
                    remainder.append(period)
                    continue
                if period.start < overlap.start:
                    remainder.append(Period(period.start, overlap.start - 1))
                if overlap.end < period.end:
                    remainder.append(Period(overlap.end + 1, period.end))
            pending = remainder
            if not pending:
                break
        for period in pending:
            result.append(replace(part, period=period))
            covered.append(period)
    return sorted(result, key=lambda s: s.period.start)


def evidence(
    rule: str,
    a: Job | None = None,
    b: Job | None = None,
    *,
    period: Period | None = None,
    org: Org | None = None,
    region: Org | None = None,
    fuzzy: bool = False,
    is_overlap: bool = False,
    **details,
) -> dict:
    primary = org or (a.org if a else None) or (b.org if b else None)
    entry = {
        "rule": rule,
        "start_ym": year_month(period.start) if period else None,
        "end_ym": year_month(period.end) if period else None,
        "overlap_months": period.months if period and is_overlap else None,
        "org_name": primary.name if primary else None,
        "region_name": region.name if region else None,
        "follow_lag_months": None,
        "is_fuzzy_edge": fuzzy,
        "precision_note": FUZZY_NOTE if fuzzy else None,
        **details,
    }
    for side, job in (("a", a), ("b", b)):
        prefix = f"official_{side}_"
        entry.update(
            {
                prefix + "title": job.title if job else None,
                prefix + "rank_level": job.rank if job else None,
                prefix + "org_name": job.org.name if job and job.org else None,
                prefix + "tenure_id": job.id if job else None,
                prefix + "precision": [job.start_precision, job.end_precision] if job else None,
            }
        )
        if job and (job.source_id or job.quote):
            entry[prefix + "source"] = {
                "id": job.source_id,
                "url": job.source_url,
                "quote": job.quote,
            }
    return entry


def evidence_for(rule: str, segment: Segment, **details) -> dict:
    return evidence(
        rule,
        segment.a,
        segment.b,
        period=segment.period,
        fuzzy=segment.fuzzy,
        is_overlap=True,
        region=matching_region(segment.a, segment.b),
        **details,
    )


class Matches:
    def __init__(self) -> None:
        self.scores: dict[str, float] = {}
        self.evidence: list[dict] = []

    def add(self, rule: str, score: float, rows: list[dict]) -> None:
        if rows:
            self.scores[rule] = max(self.scores.get(rule, 0), score)
            for row in rows:
                row["rule_score"] = score
            self.evidence.extend(rows)

    def add_overlap(self, rule: str, score: float, segments: list[Segment], **details) -> None:
        if segments:
            self.add(
                rule,
                discounted(score, segments),
                [evidence_for(rule, s, **details) for s in segments],
            )

    def result(self) -> tuple[int, float, list[dict]] | None:
        if not self.scores:
            return None
        return min(TIERS[rule] for rule in self.scores), composite_score(self.scores), self.evidence


def composite_score(scores: dict[str, float]) -> float:
    highest, *rest = sorted(scores.values(), reverse=True)
    score = highest + sum(value * (0.15 / index) for index, value in enumerate(rest, 1))
    if SECRETARY in scores and FOLLOW in scores:
        score = max(90, score)
    return round(min(100, score), 2)


def discounted(score: float, parts: list[Segment]) -> float:
    if parts and all(part.fuzzy for part in parts):
        first = parts[0].period.start
        last = parts[-1].period.end
        if last - first < 12 and first // 12 == last // 12:
            return score * FUZZY_WEIGHT
    return score


def sum_months(parts: list[Segment]) -> int:
    return sum(part.period.months for part in parts)


def leads(lead: Job, junior: Job) -> bool:
    return lead.role == "top_leader" or 0 < (junior.rank or 0) < (lead.rank or 0)


def explicit(aide: Job, owner: Person, principal: Person, name_owners: dict[str, set[str]]) -> bool:
    if aide.principal:
        return name_owners.get(aide.principal) == {principal.id}
    title = aide.title or ""
    quote = aide.quote or ""
    for name in principal.names:
        if (name not in title and name not in quote) or name_owners[name] != {principal.id}:
            continue
        service = re.escape(name) + r"(?:同志)?的?(?:专职|工作|机要)?(?:秘书(?!长)|助理)"
        if re.fullmatch(r"(?:担任|任|为)?\s*" + service, title):
            return True
        if not re.search(r"(?:秘书|助理)$", title):
            continue
        for own_name in owner.names:
            pattern = r"(?:^|[。！？；，、;\n]\s*)" + SERVICE_DATES + re.escape(own_name)
            pattern += r"(?:同志)?" + SERVICE_DATES + r"\s*(?:曾|兼)?(?:担任|任|为)\s*" + service
            if name_owners[own_name] == {owner.id} and re.search(pattern, quote):
                return True
    return False


def implicit(aide: Job, lead: Job) -> bool:
    if not aide.org or not lead.org:
        return False
    same_scope = same(aide.org, lead.org) or same(aide.region, lead.region)
    same_level = not (aide.org.level and lead.org.level) or aide.org.level == lead.org.level
    return (
        aide.org.category == "hub_office"
        and aide.role in {"secretary", "hub_staff"}
        and lead.role in LEADERS
        and 0 < (aide.rank or 0) < (lead.rank or 0)
        and same_scope
        and same_level
    )


def secretary_matches(
    found: Matches,
    aide: Person,
    lead: Person,
    left: list[Job],
    right: list[Job],
    *,
    reversed_pair: bool,
    names: dict[str, set[str]],
    thresholds: Thresholds,
) -> list[Segment]:
    history: list[Segment] = []
    inferred: dict[tuple[str, str], list[Segment]] = defaultdict(list)
    for job in left:
        direct = explicit(job, aide, lead, names)
        matches = []
        for leader_post in right:
            if not direct and not implicit(job, leader_post):
                continue
            a, b = (leader_post, job) if reversed_pair else (job, leader_post)
            if part := overlaps(a, b):
                if direct:
                    matches.append(part)
                elif scope := matching_region(job, leader_post) or job.org:
                    inferred[scope.key].append(part)
        if not direct:
            continue
        pieces = distinct_periods(matches)
        info: dict[str, Any] = {"mode": "explicit", "aide_id": aide.id, "principal_id": lead.id}
        if pieces:
            found.add_overlap(SECRETARY, 90, pieces, **info)
            history.extend(pieces)
        else:
            a, b = (None, job) if reversed_pair else (job, None)
            found.add(
                SECRETARY,
                90,
                [evidence(SECRETARY, a, b, period=job.period, region=job.region, **info)],
            )
    for matches in inferred.values():
        pieces = distinct_periods(matches)
        duration = sum_months(pieces)
        if duration >= thresholds.aide_months:
            found.add_overlap(
                SECRETARY,
                min(88, 72 + duration // 6 * 2),
                pieces,
                mode="implicit",
                aide_id=aide.id,
                principal_id=lead.id,
            )
            history.extend(pieces)
    return history


def coworker_matches(found: Matches, left: list[Job], right: list[Job], thresholds: Thresholds):
    by_org: dict[tuple[str, str], list[Segment]] = defaultdict(list)
    by_region: dict[Org, list[Segment]] = defaultdict(list)
    for a, b in product(left, right):
        if not a.org or not b.org:
            continue
        if not (part := overlaps(a, b)):
            continue
        if same(a.org, b.org):
            by_org[a.org.key].append(part)
        elif region := matching_region(a, b):
            if region.region_level in {"city", "county"} or (
                region.region_level == "province"
                and min(a.rank or 0, b.rank or 0) >= thresholds.province_rank
            ):
                by_region[region].append(part)
    team_history = []
    same_jobs = []
    for matches in by_org.values():
        parts = distinct_periods(matches)
        months = sum_months(parts)
        if months < thresholds.team_months:
            continue
        core = [
            part
            for part in matches
            if part.a.org
            and part.b.org
            and "leadership_body" in (part.a.org.kind, part.b.org.kind)
            and part.a.role in CORE_TEAM
            and part.b.role in CORE_TEAM
        ]
        core_months = sum_months(distinct_periods(core))
        score = (
            min(85, 68 + core_months // 12 * 4)
            if core_months >= thresholds.team_months
            else min(75, 55 + months // 12 * 4)
        )
        found.add_overlap(CO_ORG, score, parts)
        team_history.extend(matches)
        same_jobs.extend(parts)
    region_history = []
    # 同沿革的区划实例共享一个统计口径。
    by_lineage: dict[tuple[str, str], list[Segment]] = defaultdict(list)
    for region, matches in by_region.items():
        by_lineage[region.key].extend(matches)
    for key, matches in by_lineage.items():
        region = matching_region(matches[0].a, matches[0].b)
        assert region is not None
        blocked = [
            part.period
            for part in same_jobs
            if ((shared := matching_region(part.a, part.b)) and shared.key == key)
            or (part.a.city and part.a.city.key == key and same(part.a.city, part.b.city))
        ]
        parts = distinct_periods(matches, blocked)
        months = sum_months(parts)
        province = region.region_level == "province"
        minimum = thresholds.province_months if province else thresholds.region_months
        if months >= minimum:
            score = (
                min(55, 38 + (months - 12) // 12 * 3)
                if province
                else min(65, 45 + months // 12 * 4)
            )
            found.add_overlap(CO_REGION, score, parts)
            region_history.extend(parts)
    return team_history, region_history


def steps(jobs: list[Job]) -> list[tuple[Job, Job]]:
    """选取实际前后相接的主职轨迹，每个任期组只参与一次比较。"""
    ordered = [job for job in jobs if job.start is not None and job.start_precision == "month"]
    ordered.sort(
        key=lambda job: (
            job.start,
            job.concurrent,
            job.role not in LEADERS,
            -(job.rank or 0),
            job.id or "",
        )
    )
    periods = {}
    for job in ordered:
        periods.setdefault(job.group_id or job.id, job)
    history = list(periods.values())
    return [
        (a, b)
        for a, b in zip(history, history[1:])
        if a.period
        and not a.current
        and b.start is not None
        and a.period.start < b.start
        and a.period.end <= b.start
    ]


def changed_to_same(
    before_a: Org | None,
    after_a: Org | None,
    before_b: Org | None,
    after_b: Org | None,
) -> bool:
    return bool(
        before_a
        and before_b
        and same(after_a, after_b)
        and not same(before_a, after_a)
        and not same(before_b, after_b)
    )


def destination(old: Job, new: Job, lead_old: Job, lead_new: Job) -> Org | None:
    if changed_to_same(old.city, new.city, lead_old.city, lead_new.city):
        return new.city
    if (
        new.region
        and new.region.region_level == "province"
        and changed_to_same(old.region, new.region, lead_old.region, lead_new.region)
    ):
        return new.region
    if (
        new.system
        and (new.system.level >= 8 or (new.region and new.region.region_level == "country"))
        and changed_to_same(old.system, new.system, lead_old.system, lead_new.system)
    ):
        return new.system
    return None


def follow_matches(
    found: Matches,
    a: Person,
    b: Person,
    left: list[Job],
    right: list[Job],
    team: list[Segment],
    region: list[Segment],
    secretary: dict[str, list[Segment]],
    thresholds: Thresholds,
) -> None:
    if not (team or region or any(secretary.values())):
        return
    a_steps, b_steps = steps(left), steps(right)
    events = set()
    for reverse in (False, True):
        junior, senior = (b, a) if reverse else (a, b)
        aide_history = secretary[junior.id]
        junior_steps, senior_steps = (b_steps, a_steps) if reverse else (a_steps, b_steps)
        successor = {previous.id: subsequent for previous, subsequent in junior_steps}
        for old, new in junior_steps:
            assert new.start is not None
            co_history = [
                (part, part.a if reverse else part.b)
                for part in (*team, *region, *aide_history)
                if not part.fuzzy
                and (
                    (part.b if reverse else part.a).id == old.id
                    or (old.group_id and (part.b if reverse else part.a).group_id == old.group_id)
                )
            ]
            for part, lead_post in co_history:
                if not leads(lead_post, old) or new.start < part.period.start:
                    continue
                identifiers: dict[str, Any] = {"follower_id": junior.id, "leader_id": senior.id}
                for senior_old, senior_new in senior_steps:
                    if senior_old.id != lead_post.id and (
                        not senior_old.group_id or senior_old.group_id != lead_post.group_id
                    ):
                        continue
                    assert senior_new.start is not None
                    lag = new.start - senior_new.start
                    if not 0 <= lag <= thresholds.transfer_window:
                        continue
                    place = destination(old, new, senior_old, senior_new)
                    event = ("transfer", old.id, new.id, senior_old.id, senior_new.id)
                    if place and 0 < (old.rank or 0) <= (new.rank or 0) and event not in events:
                        events.add(event)
                        aa, bb = (senior_new, new) if reverse else (new, senior_new)
                        found.add(
                            FOLLOW,
                            min(95, 85 + (thresholds.transfer_window - lag) * 0.4),
                            [
                                evidence(
                                    FOLLOW,
                                    aa,
                                    bb,
                                    period=Period(senior_new.start, new.start),
                                    region=place if place.region_level else None,
                                    org=place if not place.region_level else None,
                                    mode="transfer",
                                    follow_lag_months=lag,
                                    prior_tenure_ids=[senior_old.id, old.id],
                                    **identifiers,
                                )
                            ],
                        )
                # 直属凭据取单位内明确主官和级差，或有方向的秘书/幕僚历史。
                junior_post = part.b if reverse else part.a
                direct = part in aide_history or (
                    part in team
                    and lead_post.role == "top_leader"
                    and junior_post.role == "deputy_leader"
                    and junior_post.org is not None
                    and junior_post.org.kind == "leadership_body"
                    and 0 < (old.rank or 0) < (lead_post.rank or 0)
                )
                if not direct or not 0 < (old.rank or 0) < (new.rank or 0):
                    continue
                anchors = [min(part.period.end, new.start)]
                anchors.extend(
                    step.start
                    for previous, step in senior_steps
                    if step.start is not None
                    and previous.id == lead_post.id
                    and 0 < (previous.rank or 0) < (step.rank or 0)
                    and step.start <= new.start
                )
                anchor = max(anchors)
                promoted = new
                while (
                    promoted.start is not None
                    and promoted.start - anchor <= thresholds.promotion_window
                ):
                    event = ("promotion", old.id, promoted.id, lead_post.id, anchor)
                    if event not in events:
                        events.add(event)
                        a_job, b_job = (lead_post, promoted) if reverse else (promoted, lead_post)
                        found.add(
                            FOLLOW,
                            70 if (promoted.rank or 0) - (old.rank or 0) == 1 else 78,
                            [
                                evidence(
                                    FOLLOW,
                                    a_job,
                                    b_job,
                                    period=Period(anchor, promoted.start),
                                    region=promoted.region,
                                    org=promoted.org,
                                    mode="promotion",
                                    follow_lag_months=promoted.start - anchor,
                                    prior_tenure_ids=[lead_post.id, old.id],
                                    **identifiers,
                                )
                            ],
                        )
                    later = successor.get(promoted.id)
                    if later is None or (later.rank or 0) <= (promoted.rank or 0):
                        break
                    promoted = later


def background_matches(found: Matches, a: Person, b: Person) -> None:
    if same(a.home, b.home) and a.home and a.home.region_level == "county":
        found.add(BACKGROUND, 20, [evidence(BACKGROUND, region=a.home, mode="hometown")])
    elif a.home_city and same(a.home_city, b.home_city):
        found.add(BACKGROUND, 12, [evidence(BACKGROUND, region=a.home_city, mode="hometown")])
    a_study = [job for job in a.jobs if job.kind != "employment"]
    b_study = [job for job in b.jobs if job.kind != "employment"]
    concurrent: dict[tuple[str, str], list[Segment]] = defaultdict(list)
    alumni: dict[tuple[str, str], tuple[Job, Job]] = {}
    for left, right in product(a_study, b_study):
        if not left.org or left.org.key[0] == "ambiguous_school" or not same(left.org, right.org):
            continue
        training = left.org.category == "training" or "training" in (left.kind, right.kind)
        if (
            training
            and left.org.category != "training"
            and (not right.org or right.org.category != "training")
        ):
            continue
        if part := overlaps(left, right):
            concurrent[left.org.key].append(part)
        elif not training and left.org.kind == "school":
            alumni[left.org.key] = left, right
    for key, matches in concurrent.items():
        parts = distinct_periods(matches)
        school = parts[0].a.org
        if school and school.category == "training":
            found.add_overlap(BACKGROUND, 40, parts, mode="training")
        elif school and school.kind == "school":
            cohort = any(
                part.a.period
                and part.b.period
                and part.a.period.start == part.b.period.start
                and part.a.start_precision == part.b.start_precision
                for part in parts
            )
            found.add_overlap(
                BACKGROUND, 35 if cohort else 30, parts, mode="cohort" if cohort else "school"
            )
        alumni.pop(key, None)
    for left, right in alumni.values():
        found.add(BACKGROUND, 15, [evidence(BACKGROUND, left, right, mode="alumni")])


def evaluate(a: Person, b: Person, names: dict[str, set[str]], thresholds: Thresholds = DEFAULTS):
    found = Matches()
    left = [job for job in a.jobs if job.kind == "employment"]
    right = [job for job in b.jobs if job.kind == "employment"]
    team, region = coworker_matches(found, left, right, thresholds)
    a_as_aide = secretary_matches(
        found,
        a,
        b,
        left,
        right,
        reversed_pair=False,
        names=names,
        thresholds=thresholds,
    )
    b_as_aide = secretary_matches(
        found,
        b,
        a,
        right,
        left,
        reversed_pair=True,
        names=names,
        thresholds=thresholds,
    )
    follow_matches(
        found, a, b, left, right, team, region, {a.id: a_as_aide, b.id: b_as_aide}, thresholds
    )
    background_matches(found, a, b)
    return found.result()
