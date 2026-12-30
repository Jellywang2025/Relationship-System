import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import type { TaskList } from "./ingestionApi";
import { EvidenceSummary } from "./RelationEvidence";
import { Loading, useLoad, type Org } from "./recordUi";
import { comparisonUrl, edgeCaption, edgeKey, headlineEvidence, type RelationSummary } from "./relationship";

export function useHomeOverview(enabled: boolean) {
  const summary = useLoad<RelationSummary>(enabled ? "/api/relations/summary" : null);
  const queue = useLoad<TaskList>(enabled ? "/api/ingestion/tasks?limit=1" : null);
  return { summary, queue };
}

export function OverviewStats({ people, orgs, home }: {
  people: number; orgs: Org[]; home: ReturnType<typeof useHomeOverview>;
}) {
  const { summary, queue } = home;
  const stats = [
    { label: "已入库官员", count: people, unit: "人", subline: <Link className="text-action" to="/officials">查看档案 <ArrowRight size={14} /></Link> },
    { label: "标准化机构节点", count: orgs.length, unit: "个", subline: <span>已登记别名 {orgs.reduce((sum, org) => sum + org.aliases.length, 0)} 条</span> },
    { label: "自动发现强关联线索", count: summary.data?.total, unit: "对",
      subline: summary.data && <span className="confirmed">已人工确认 {summary.data.confirmed} 对</span> },
    { label: "待人工核对队列", count: queue.data && (queue.data.counts.pending_review ?? 0), unit: "条",
      subline: <Link className="text-action" to="/ingestion">立即核对 <ArrowRight size={14} /></Link> },
  ];
  return <>
    <div className="overview-stats" aria-label="知识库概览">{stats.map(({ label, count, unit, subline }) =>
      <div className="panel stat-card" key={label}><span>{label}</span>
        <div><strong className="numeric">{count ?? "—"}</strong> {unit}</div>
        <div>{subline}</div>
      </div>)}</div>
    <Loading busy={summary.busy || queue.busy} error={summary.error ?? queue.error} />
  </>;
}

export function HighScoreActivity({ data }: { data?: RelationSummary }) {
  if (!data) return null;
  const names = new Map(data.nodes.map((person) => [person.id, person.name]));
  return <section className="stack" aria-label="高分强关联线索">
    <div className="record-heading"><h2>高分强关联线索</h2>
      <Link className="text-action" to="/graph">查看图谱 <ArrowRight size={14} /></Link></div>
    <ul className="panel activity-list">
      {!data.edges.length && <li className="muted">当前没有强关联线索。</li>}
      {data.edges.map((edge) => {
        const brief = headlineEvidence(edge);
        return <li className="activity-item" key={edgeKey(edge)}>
        <div className="record-heading">
          <strong>{names.get(edge.official_a_id)} ↔ {names.get(edge.official_b_id)}</strong>
          <b className="numeric relation-tag strong">{edge.composite_score}分</b>
        </div>
        <p className="muted">{edgeCaption(edge)}</p>
        {brief && <EvidenceSummary row={brief} />}
        <Link className="text-action" to={comparisonUrl(edge.official_a_id, edge.official_b_id)}>
          时间轴核验 <ArrowRight size={14} />
        </Link>
        </li>;
      })}
    </ul>
  </section>;
}
