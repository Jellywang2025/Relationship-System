import { CalendarRange } from "lucide-react";
import type { CSSProperties } from "react";
import { dateLabel, ranks, type Org, type Profile, type Tenure } from "./recordUi";
import { evidenceRange, monthIndex, type Evidence } from "./relationship";

function institution(term: Tenure | undefined, orgNames: Map<string, string>) {
  return term && ((term.org_node_id && orgNames.get(term.org_node_id)) || term.raw_org_name);
}

function transferPosts(profiles: Profile[], row: Evidence, orgNames: Map<string, string>) {
  return [row.leader_id, row.follower_id].flatMap((id) => {
    const person = profiles.find((profile) => profile.id === id);
    if (!person) return [];
    const previous = person.tenures.find((term) => row.prior_tenure_ids?.includes(term.id));
    const next = person.tenures.find((term) => term.id === row.official_a_tenure_id || term.id === row.official_b_tenure_id);
    return [{
      name: person.name,
      origin: institution(previous, orgNames),
      destination: institution(next, orgNames) || row.region_name || row.org_name,
      leading: id === row.leader_id,
    }];
  });
}

function plottedTerms(profile: Profile, orgNames: Map<string, string>, currentMonth: number) {
  return profile.tenures.flatMap((term) => {
    const start = term.start_ym;
    const end = term.is_current ? currentMonth : term.end_ym;
    if (!start || !end || end < start) return [];
    const group = profile.tenure_groups.find((item) => item.id === term.tenure_group_id);
    return [{
      id: term.id,
      start: monthIndex(start),
      end: monthIndex(end),
      title: term.title,
      org: institution(term, orgNames),
      rank: ranks[group?.max_rank_level ?? term.rank_level],
      dates: dateLabel(start, term.start_precision) + "–" + (term.is_current ? "至今" : dateLabel(end, term.end_precision)),
    }];
  }).sort((a, b) => a.start - b.start || b.end - a.end);
}

export function DualTimeline({ a, b, evidence, orgs }: { a: Profile; b: Profile; evidence: Evidence[]; orgs: Org[] }) {
  const today = new Date();
  const currentMonth = today.getUTCFullYear() * 100 + today.getUTCMonth() + 1;
  const orgNames = new Map(orgs.map((org) => [org.id, org.name]));
  const lanes = [a, b].map((person) => ({ person, terms: plottedTerms(person, orgNames, currentMonth) }));
  const windows = new Map<string, { row: Evidence; start: number; end: number }>();
  for (const row of evidence) {
    if (row.start_ym === null || row.end_ym === null) continue;
    const duration = row.overlap_months ?? row.follow_lag_months;
    if (duration === null) continue;
    const kind = row.overlap_months !== null ? "overlap" : row.mode;
    windows.set(`${kind}/${row.start_ym}/${row.end_ym}/${duration}`,
      { row, start: monthIndex(row.start_ym), end: monthIndex(row.end_ym) });
  }
  const bands = [...windows.values()];
  const intervals = [
    ...lanes.flatMap((lane) => lane.terms),
    ...bands,
  ];
  const first = Math.floor(Math.min(...intervals.map((item) => item.start)) / 12);
  const last = Math.floor(Math.max(...intervals.map((item) => item.end)) / 12);
  const months = (last - first + 1) * 12;
  const step = Math.max(1, Math.ceil((last - first + 1) / 8));
  const years = intervals.length ? Array.from({ length: Math.floor((last - first) / step) + 1 }, (_, index) => first + index * step) : [];
  function span(start: number, end: number): CSSProperties {
    return { left: ((start - first * 12) * 100 / months) + "%", width: ((end - start + 1) * 100 / months) + "%" };
  }

  return <section className="swimlane stack" aria-label="双人履历比较">
    <div className="record-heading"><h3><CalendarRange size={17} aria-hidden="true" /> 双人并排履历泳道时间轴</h3>
      {!!years.length && <span className="numeric muted">{first}–{last}</span>}</div>
    {!years.length ? <p className="muted">暂无起止年月可定位的履历。</p> : <>
      <div className="swim-legend records-controls">
        <span><i className="overlap-sample" />履历重合带</span>
        <span><i className="follow-sample" />调动与升迁时间差</span>
      </div>
      <div className="swim-grid">
        <div className="swim-axis-title">人物 / 年份</div>
        <div className="swim-axis numeric">{years.map((year) => <span key={year}
          style={{ left: span(year * 12, year * 12).left }}>{year}</span>)}</div>
        <div className="swim-overlay" aria-hidden="true">
          {years.map((year) => <i key={year} className="swim-tick" style={{ left: span(year * 12, year * 12).left }} />)}
          {bands.filter(({ row }) => row.overlap_months !== null).map(({ row, start, end }, index) =>
            <i className="swim-overlap" key={row.rule + index} style={span(start, end)} />)}
          {bands.filter(({ row }) => row.mode === "transfer").map(({ row, start, end }, index) =>
            <i className="swim-follow" key={row.rule + index} style={span(start, end)} />)}
        </div>
        {lanes.map(({ person, terms }, index) => {
          const tracks: number[] = [];
          return <div className="swim-lane" key={person.id}>
            <div className="swim-person" style={{ gridRow: index + 2 }}>
              <strong>{person.name}</strong><small>{index ? "关联人" : "焦点官员"}</small>
            </div>
            <div className={"swim-track " + (index ? "peer" : "focus")} style={{ gridRow: index + 2 }}>
              {terms.map((term) => {
                const available = tracks.findIndex((end) => end < term.start);
                const row = available >= 0 ? available : tracks.length;
                tracks[row] = term.end;
                const caption = [term.title, term.org, term.rank].filter(Boolean).join(" · ");
                return <span className="swim-job" key={term.id} title={term.dates + " " + caption}
                  style={{ ...span(term.start, term.end), top: 8 + row * 43 }}>
                  <small className="numeric">{term.dates}</small><strong>{term.title}</strong>
                </span>;
              })}
              <div style={{ height: Math.max(55, tracks.length * 43 + 8) }} />
              {!terms.length && <span className="swim-undated muted">无可定位任期</span>}
            </div>
          </div>;
        })}
      </div>
      <div className="records-controls swim-marks">{bands.map(({ row }, index) => <span
        key={row.rule + index} className={row.overlap_months !== null ? "relation-tag strong" : "relation-tag medium"}>
        <span className="numeric">{evidenceRange(row)}</span> · {row.overlap_months !== null
          ? "重合 " + row.overlap_months + " 个月" : "间隔 " + row.follow_lag_months + " 个月"}
      </span>)}</div>
      {bands.some(({ row }) => row.mode === "transfer") && <ul className="transfer-events" aria-label="异地跟随调动">
        {bands.filter(({ row }) => row.mode === "transfer").map(({ row }, index) =>
          <li key={index}>
            <strong className="numeric">{evidenceRange(row)} · 间隔 {row.follow_lag_months} 个月</strong>
            {transferPosts([a, b], row, orgNames).map(({ name, leading, origin, destination }, side) => <p key={side}>
              <strong>{name}{leading ? "先调任" : "随后调入"}</strong>
              <span>{origin && destination ? origin + " → " + destination : destination ?? "任职地待核实"}</span>
            </p>)}
          </li>)}
      </ul>}
    </>}
  </section>;
}
