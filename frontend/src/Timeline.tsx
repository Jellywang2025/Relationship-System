import { History } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { RelationshipPaths } from "./RelationshipPaths";
import { comparisonUrl } from "./relationship";
import {
  type Items, type Org, dateLabel, field, Loading, numeric, OrgOptions, ranks, RecordForm,
  saveRecord, useAction, useLoad,
} from "./recordUi";

type Period = {
  id: string; title: string; org_name: string; rank_level: number; overlap_months: number;
  overlap_start_ym: number; overlap_end_ym: number; start_precision: string; end_precision: string;
};
type Snapshot = { official_id: string; name: string; overlap_months: number; tenures: Period[] };
type Window = { start: number; end: number };

function nextMonth(value: number) { return value % 100 === 12 ? value + 89 : value + 1; }
function previousMonth(value: number) { return value % 100 === 1 ? value - 89 : value - 1; }
function monthIndex(value: number) { return Math.floor(value / 100) * 12 + value % 100 - 1; }
function compactMonth(value: number) { return Math.floor(value / 100) + "." + String(value % 100).padStart(2, "0"); }

function Comparison({ people }: { people: Snapshot[] }) {
  const boundaries = [...new Set(people.flatMap((person) => person.tenures.flatMap((row) =>
    [row.overlap_start_ym, nextMonth(row.overlap_end_ym)])))].sort((a, b) => a - b);
  return <section className="panel stack records-panel"><h2>并排时间轴</h2>
    <table className="compare-table">
      <thead><tr><th scope="col">年月</th>{people.map((person) => <th scope="col" key={person.official_id}>{person.name}</th>)}</tr></thead>
      <tbody>{boundaries.slice(0, -1).map((start, index) => {
        const end = previousMonth(boundaries[index + 1]);
        const matches = people.map((person) => person.tenures.filter((row) => row.overlap_start_ym <= start && row.overlap_end_ym >= end));
        return <tr key={start} className={matches.every((rows) => rows.length) ? "shared-period" : undefined}>
          <th scope="row" className="numeric">{dateLabel(start)}{start !== end && ` 至 ${dateLabel(end)}`}</th>
          {matches.map((rows, column) => <td key={people[column].official_id}>
            {rows.length ? rows.map((row) => <p key={row.id}>{row.title} · {row.org_name}</p>) : "—"}
          </td>)}
        </tr>;
      })}</tbody>
    </table>
  </section>;
}

function SnapshotRows({ person, range, selected, disabled, toggle }: {
  person: Snapshot; range: Window; selected: boolean; disabled: boolean; toggle: () => void;
}) {
  const action = useAction();
  const start = monthIndex(range.start);
  const months = monthIndex(range.end) - start + 1;
  const rows = person.tenures.length;
  return <tbody className={selected ? "snapshot-selected" : undefined}>{person.tenures.map((row, index) => <tr key={row.id}>
    {index === 0 && <>
    <td rowSpan={rows} className="snapshot-select">
      <label className="check-row"><input type="checkbox" checked={selected} onChange={toggle} disabled={disabled}
        aria-label={`将${person.name}加入对比`} /></label>
    </td>
    <th scope="rowgroup" rowSpan={rows} className="snapshot-name">
      <Link className="record-link" to={`/officials/${person.official_id}`}>{person.name}</Link>
    </th>
    </>}
    <td className="snapshot-rank">{ranks[row.rank_level]}</td>
    <td className="snapshot-org">{row.org_name}</td>
    <td className="snapshot-title">{row.title}</td>
    <td className="snapshot-period"><div className="period">
      <div className="period-track" aria-hidden="true"><span style={{
        marginInlineStart: `${(monthIndex(row.overlap_start_ym) - start) / months * 100}%`,
        width: `${row.overlap_months / months * 100}%`,
      }} /></div>
      <small className="numeric">{compactMonth(row.overlap_start_ym)}–{compactMonth(row.overlap_end_ym)} · {row.overlap_months}个月
        {(row.start_precision === "year" || row.end_precision === "year") && " · 年份精度"}</small>
    </div></td>
    {index === 0 && <td rowSpan={rows} className="snapshot-duration">
      <p className="numeric">切片内全部任职 {person.overlap_months} 个月</p>
      <details><summary>加入专题</summary>
        {action.message}
        <RecordForm className="topic-form" button="加入专题" busy={action.busy} submit={(data, form) => void action.run(async () => {
          await saveRecord(`/api/officials/${person.official_id}/topics`, { topic: String(data.get("topic") ?? "") });
          form.reset();
        }, "已加入专题")}>
          <label>专题名称<textarea name="topic" rows={1} required maxLength={256} /></label>
        </RecordForm>
      </details>
    </td>}
  </tr>)}</tbody>;
}

export function Timeline() {
  const orgs = useLoad<Items<Org>>("/api/orgs");
  const [query, setQuery] = useState<string | null>(null);
  const [range, setRange] = useState<Window | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [minRank, setMinRank] = useState(0);
  const result = useLoad<Items<Snapshot>>(query);
  const people = (result.data?.items ?? []).filter((person) => person.tenures.some((row) => row.rank_level >= minRank));
  const compare = selected.flatMap((id) => people.find((person) => person.official_id === id) ?? []);
  return <div className="stack timeline">
    <header className="page-title"><h1>历史时空还原与路径追踪</h1></header>
    <section className="panel records-panel timeline-panel">
      <div className="timeline-filters stack">
      <h2 className="section-heading">历史时空切片查询</h2>
      <Loading busy={orgs.busy} error={orgs.error} />
      {orgs.data && <RecordForm className="snapshot-form" button="查询任职" busy={result.busy} submit={(data) => {
        const start = numeric(data, "start");
        const end = numeric(data, "end");
        if (start === null || end === null) return;
        const parameters = new URLSearchParams({
          org_id: field(data, "org"), start_ym: String(start), end_ym: String(end),
          include_descendants: String(data.has("descendants")),
        });
        const path = "/api/timeline?" + parameters.toString();
        if (query === path) result.refresh();
        else { setSelected([]); setRange({ start, end }); setQuery(path); }
      }}>
        <label>机构或行政区划<select name="org" required><OrgOptions orgs={orgs.data.items} empty="请选择" /></select></label>
        <label className="check-row"><input name="descendants" type="checkbox" />包含下辖机构</label>
        <label>起始年月<input type="month" name="start" required min="1000-01" max="9999-12" /></label>
        <label>结束年月<input type="month" name="end" required min="1000-01" max="9999-12" /></label>
        <label>至少一段任职达到<select value={minRank} onChange={(event) => {
          setMinRank(Number(event.target.value)); setSelected([]);
        }}><option value={0}>不限</option>{ranks.slice(1).map((rank, index) =>
          <option value={index + 1} key={rank}>{rank}及以上</option>)}</select></label>
      </RecordForm>}
      </div>
      <Loading busy={result.busy} error={result.error} />
      {result.data && range && <>
      <div className="snapshot-summary record-heading">
        <h2><span className="numeric">{people.length}</span> 位任职人员</h2>
        {people.length > 0 && <p className="muted">已选 <span className="numeric">{compare.length}</span> 人对比
          {compare.length === 2 && <Link to={comparisonUrl(compare[0].official_id, compare[1].official_id)}
            className="text-action">查看双人泳道</Link>}
        </p>}
      </div>
      {!people.length ? <p className="timeline-empty muted">该时空切片没有查到任职履历。</p> : <table className="snapshot-table">
        <thead><tr><th scope="col">对比</th><th scope="col">官员姓名</th><th scope="col">职级</th>
          <th scope="col">任职机构</th><th scope="col">任职职务</th>
          <th scope="col"><History size={15} aria-hidden="true" /> 在岗时间轴
            <small className="numeric">{compactMonth(range.start)}–{compactMonth(range.end)}</small></th>
          <th scope="col">时长与专题</th></tr></thead>
        {people.map((person) => <SnapshotRows key={person.official_id} person={person} range={range}
        selected={selected.includes(person.official_id)} disabled={selected.length === 2 && !selected.includes(person.official_id)}
        toggle={() => setSelected((ids) => ids.includes(person.official_id)
          ? ids.filter((id) => id !== person.official_id) : [...ids, person.official_id])} />)}
      </table>}
      </>}
    </section>
    {compare.length === 2 && <div id="timeline-comparison"><Comparison people={compare} /></div>}
    <RelationshipPaths />
  </div>;
}
