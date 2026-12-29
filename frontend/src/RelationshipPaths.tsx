import { ArrowLeftRight, Route } from "lucide-react";
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { PeopleOptions } from "./GraphPage";
import { RelationEvidence } from "./RelationEvidence";
import { Loading, type Items, useLoad } from "./recordUi";
import { comparisonUrl, edgeCaption, edgeKey, edgeTone, type GraphPerson, type Path } from "./relationship";

function PathPersonField({ label, value, people, change }: {
  label: string; value: string; people: GraphPerson[]; change: (id: string) => void;
}) {
  const [text, setText] = useState("");
  const query = text.trim().toLocaleLowerCase();
  const matches = query ? people.filter((person) => person.id === value ||
    `${person.name} ${person.current_title ?? ""}`.toLocaleLowerCase().includes(query)) : people;
  return <div className="path-person-field">
    <label>{label}<select required value={value} onChange={(event) => change(event.target.value)}>
      <PeopleOptions people={matches} />
    </select></label>
    <details><summary>按姓名筛选</summary>
      <input type="search" aria-label={`筛选${label}`} value={text} onChange={(event) => setText(event.target.value)} />
    </details>
  </div>;
}

function PathResult({ path, index }: { path: Path; index: number }) {
  return <article className="panel stack path-result">
    <div className="record-heading"><h3>路径 {index + 1} · {path.edges.length} 跳</h3></div>
    <div className="path-chain" style={{ gridTemplateColumns: `repeat(${path.edges.length}, minmax(0, 1fr) minmax(0, 1.1fr)) minmax(0, 1fr)` }}>
      {path.nodes.map((person, index) => <Fragment key={person.id}>
        {index > 0 && <span className={"path-edge " + edgeTone(path.edges[index - 1])}>
          {edgeCaption(path.edges[index - 1])}
          {path.edges[index - 1].evidence.length > 0 && ` · ${path.edges[index - 1].composite_score}分`}
        </span>}
        <Link className="path-person" to={"/officials/" + person.id}>
          <strong>{person.name}</strong>{person.current_title && <small>{person.current_title}</small>}
        </Link>
      </Fragment>)}
    </div>
    {path.edges.map((edge, i) => <details key={edgeKey(edge)}>
      <summary>第 {i + 1} 跳证据 · {path.nodes[i].name} ↔ {path.nodes[i + 1].name}</summary>
      <div className="stack path-edge-proof">
        <RelationEvidence edge={edge} people={path.nodes} />
        <Link className="text-action" to={comparisonUrl(path.nodes[i].id, path.nodes[i + 1].id)}>并排时间轴核验</Link>
      </div>
    </details>)}
  </article>;
}

export function RelationshipPaths() {
  const people = useLoad<Items<GraphPerson>>("/api/officials");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [maxTier, setMaxTier] = useState(1);
  const [maxHops, setMaxHops] = useState(3);
  const [query, setQuery] = useState<string | null>(null);
  const result = useLoad<{ paths: Path[] }>(query);
  return <section id="paths" className="panel path-panel">
    <header className="stack path-filters">
      <h2 className="section-heading">任意两人关系路径查询</h2>
      <Loading busy={people.busy} error={people.error} />
      {people.data && <form className="path-form" onSubmit={(event) => {
        event.preventDefault();
        const path = "/api/paths?" + new URLSearchParams({
          from_id: from, to_id: to, max_hops: String(maxHops), max_tier: String(maxTier),
        });
        if (query === path) result.refresh(); else setQuery(path);
      }}>
        <PathPersonField label="起点人物" value={from} people={people.data.items} change={(id) => { setFrom(id); setQuery(null); }} />
        <button className="button secondary path-swap" type="button" aria-label="交换起点与终点"
          disabled={!from && !to} onClick={() => { setFrom(to); setTo(from); setQuery(null); }}>
          <ArrowLeftRight size={16} aria-hidden="true" />
        </button>
        <PathPersonField label="终点人物" value={to} people={people.data.items} change={(id) => { setTo(id); setQuery(null); }} />
        <label>最大跳数<select value={maxHops} onChange={(event) => { setMaxHops(Number(event.target.value)); setQuery(null); }}>
          <option value={2}>2 跳</option><option value={3}>3 跳</option>
        </select></label>
        <label>允许经过<select value={maxTier} onChange={(event) => { setMaxTier(Number(event.target.value)); setQuery(null); }}>
          <option value={1}>人工确认与强关联</option><option value={2}>另含中关联</option><option value={3}>全部未排除关联</option>
        </select></label>
        <button className="button primary" disabled={!from || !to || from === to || result.busy}>
          <Route size={16} aria-hidden="true" /> 查找最短路径
        </button>
      </form>}
      {from && from === to && <p className="medium-text">请选择两位不同的人物。</p>}
    </header>
    <div className="path-results stack">
      <Loading busy={result.busy} error={result.error} />
      {result.data && <>
        <p role="status">{result.data.paths.length
          ? `找到 ${result.data.paths.length} 条最短路径`
          : "此范围内没有可用的关系路径。"}</p>
        {result.data.paths.map((path, index) => <PathResult key={path.nodes.map((person) => person.id).join("/")} path={path} index={index} />)}
      </>}
    </div>
  </section>;
}
