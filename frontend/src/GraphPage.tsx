import { CalendarRange, GitCompareArrows } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { EdgeBadges, RelationActions, RelationEvidence } from "./RelationEvidence";
import { Loading, type Items, useLoad } from "./recordUi";
import {
  comparisonUrl, edgeCaption, edgeKey, type Edge, type GraphPerson, type Network, otherId, tiers,
} from "./relationship";

const GraphCanvas = lazy(() => import("./GraphCanvas"));
type Window = { start: number; end: number };

export function PeopleOptions({ people, empty = "请选择" }: { people: GraphPerson[]; empty?: string }) {
  return <><option value="">{empty}</option>{people.map((person) =>
    <option key={person.id} value={person.id}>{person.name}{person.current_title && " · " + person.current_title}</option>)}</>;
}

export function visibleGraph(network: Network, focus: string): Network {
  const byId = new Map(network.nodes.map((node) => [node.id, node]));
  const direct = network.edges.filter((edge) => edge.official_a_id === focus || edge.official_b_id === focus);
  const indirect = network.edges.filter((edge) => edge.official_a_id !== focus && edge.official_b_id !== focus);
  const ordered = [...direct, ...indirect];
  // 服务端已按确认状态、层级和得分排列证据。直连优先占用画布名额。
  const candidates = new Set([focus, ...ordered.flatMap((edge) => [edge.official_a_id, edge.official_b_id])]);
  const ids = new Set([...candidates].filter((id) => byId.has(id)).slice(0, 64));
  const edges = ordered.filter((edge) => ids.has(edge.official_a_id) && ids.has(edge.official_b_id)).slice(0, 160);
  const endpoints = new Set(edges.flatMap((edge) => [edge.official_a_id, edge.official_b_id]));
  const nodes = [...ids].filter((id) => id === focus || endpoints.has(id)).map((id) => byId.get(id)!);
  return { nodes, edges };
}

function EvidencePanel({ edge, people, focus, refresh }: {
  edge: Edge; people: GraphPerson[]; focus: string; refresh: () => void;
}) {
  const ordered = edge.official_a_id === focus || edge.official_b_id === focus
    ? [focus, otherId(edge, focus)] : [edge.official_a_id, edge.official_b_id];
  const parties = ordered.map((id) => people.find((person) => person.id === id));
  return <aside className="panel stack graph-evidence" aria-label="关系证据">
    <div className="record-heading"><h2>{parties.map((person) => person?.name).join(" ↔ ")}</h2>
      {edge.evidence.length > 0 && <strong className="numeric score strong">{edge.composite_score}分</strong>}</div>
    <p className="muted">{parties.map((person) => person?.current_title).filter(Boolean).join(" · ")}</p>
    <EdgeBadges edge={edge} />
    <h3>关联证据链（{edge.evidence.length}）</h3>
    <RelationEvidence edge={edge} people={people} />
    <Link className="button primary" to={comparisonUrl(...ordered as [string, string])}>
      <GitCompareArrows size={16} aria-hidden="true" /> 并排时间轴对比
    </Link>
    <RelationActions edge={edge} refresh={refresh} />
  </aside>;
}

export function GraphPage() {
  const [params, setParams] = useSearchParams();
  const people = useLoad<Items<GraphPerson>>("/api/officials");
  const focus = params.get("focus") || people.data?.items[0]?.id || "";
  return <div className="stack graph-page">
    <header className="page-title"><h1>关系图谱</h1></header>
    <Loading busy={people.busy} error={people.error} />
    {people.data?.items.length === 0 && <p className="panel">建立官员档案后即可查看关系图谱。</p>}
    {people.data && focus && <GraphExplorer key={focus} focus={focus} people={people.data.items}
      compare={params.get("compare")} refocus={(id) => setParams({ focus: id })} />}
  </div>;
}

function GraphExplorer({ focus, people, compare, refocus }: {
  focus: string; people: GraphPerson[]; compare: string | null; refocus: (id: string) => void;
}) {
  const year = new Date().getFullYear();
  const [depth, setDepth] = useState(1);
  const [tier, setTier] = useState(1);
  const [range, setRange] = useState<Window | null>(null);
  const [picked, setPicked] = useState("");
  const [edgePage, setEdgePage] = useState(0);
  const unfiltered = useLoad<Network>("/api/graph?" + new URLSearchParams({ focus_id: focus, depth: String(depth), max_tier: String(tier) }));
  const bounds = useMemo(() => {
    const dates = { start: year - 10, end: year };
    for (const edge of unfiltered.data?.edges ?? []) {
      for (const row of edge.evidence) {
        if (row.start_ym !== null) dates.start = Math.min(dates.start, Math.floor(row.start_ym / 100));
        if (row.end_ym !== null) dates.end = Math.max(dates.end, Math.floor(row.end_ym / 100));
      }
    }
    return dates;
  }, [unfiltered.data, year]);
  const effective = range ?? bounds;
  const filtered = useLoad<Network>(range ? "/api/graph?" + new URLSearchParams({
    focus_id: focus, depth: String(depth), max_tier: String(tier),
    start_ym: String(range.start * 100 + 1), end_ym: String(range.end * 100 + 12),
  }) : null, 120);
  const result = range ? filtered : unfiltered;
  const data = result.data;
  const graph = useMemo(() => data && visibleGraph(data, focus), [data, focus]);
  const edges = data?.edges ?? [];
  const selected = edges.find((edge) => edgeKey(edge) === picked)
    ?? edges.find((edge) => compare && (edge.official_a_id === focus || edge.official_b_id === focus) && otherId(edge, focus) === compare)
    ?? edges[0];
  const name = (id: string) => data?.nodes.find((node) => node.id === id)?.name ?? "关联人物";
  function refresh() { unfiltered.refresh(); filtered.refresh(); }

  return <>
    <div className="panel graph-controls">
      <label>中心人物<select value={focus} onChange={(event) => { if (event.target.value) refocus(event.target.value); }}>
        <PeopleOptions people={people} />
      </select></label>
      <div className="records-controls" aria-label="展开范围">{[1, 2].map((hops) =>
        <button className={"button " + (depth === hops ? "primary" : "secondary")} key={hops}
          aria-pressed={depth === hops} onClick={() => { setDepth(hops); setEdgePage(0); }}>{hops} 跳{hops === 1 ? "直连" : "扩展"}</button>)}
      </div>
      <label>显示关系<select value={tier} onChange={(event) => { setTier(Number(event.target.value)); setEdgePage(0); }}>
        <option value={1}>人工确认与强关联</option><option value={2}>另含中关联</option><option value={3}>全部未排除关联</option>
      </select></label>
    </div>
    <Loading busy={result.busy} error={result.error} />
    <div className="graph-layout">
      <div className="panel graph-main stack">
        {graph && <Suspense fallback={<p role="status">正在加载图谱…</p>}>
          <GraphCanvas network={graph} focus={focus} selected={selected && edgeKey(selected)} select={setPicked}
            refocus={(id) => { if (id !== focus) refocus(id); }} />
        </Suspense>}
        <div className="graph-legend records-controls">
          <span><i className="line-confirmed" /> 人工确认</span>
          <span><i className="line-inferred" /> 系统推演</span>
          <span><i className="line-medium" /> 中关联</span>
        </div>
        <section className="panel graph-window stack" aria-label="图谱时间窗口">
          <div className="record-heading">
            <h2><CalendarRange size={17} aria-hidden="true" /> 时间窗口</h2>
            <button className="button subtle" disabled={!range} onClick={() => { setRange(null); setEdgePage(0); }}>重置为全时段</button>
          </div>
          <div className="range-controls">
            <label>起始年份 <span className="numeric">{effective.start}</span>
              <input type="range" min={Math.min(bounds.start, effective.start)} max={effective.end} value={effective.start}
                onChange={(event) => { setRange({ ...effective, start: Number(event.target.value) }); setEdgePage(0); }} />
            </label>
            <label>结束年份 <span className="numeric">{effective.end}</span>
              <input type="range" min={effective.start} max={Math.max(bounds.end, effective.end)} value={effective.end}
                onChange={(event) => { setRange({ ...effective, end: Number(event.target.value) }); setEdgePage(0); }} />
            </label>
          </div>
          {data && <p role="status">有效连线 <strong className="numeric">{edges.length}</strong> 条 · 人物 <strong className="numeric">{data.nodes.length}</strong> 人</p>}
          {graph && graph.edges.length < edges.length && <p>画布优先显示与中心人物直连的线索，共 {graph.edges.length} 条连线。全部证据可在下方逐对查看。</p>}
        </section>
        {edges.length > 0 && <details className="graph-edge-picker">
          <summary>按人物对查看证据</summary>
          <ul>{edges.slice(edgePage * 12, (edgePage + 1) * 12).map((edge) =>
            <li key={edgeKey(edge)}><button className="button subtle" type="button" onClick={() => setPicked(edgeKey(edge))}
              aria-pressed={selected === edge}>
              {name(edge.official_a_id)} ↔ {name(edge.official_b_id)} · {edge.manual_status === "confirmed" ? edgeCaption(edge) : tiers[edge.tier]}
            </button></li>)}</ul>
          <div className="records-controls">
            <button className="button secondary" type="button" disabled={edgePage === 0} onClick={() => setEdgePage(edgePage - 1)}>上一页</button>
            <button className="button secondary" type="button" disabled={(edgePage + 1) * 12 >= edges.length} onClick={() => setEdgePage(edgePage + 1)}>下一页</button>
          </div>
        </details>}
      </div>
      {selected && data ? <EvidencePanel key={edgeKey(selected)} edge={selected} people={data.nodes} focus={focus} refresh={refresh} />
        : data && <aside className="panel graph-evidence"><p>当前范围没有可查看的连线。</p></aside>}
    </div>
  </>;
}
