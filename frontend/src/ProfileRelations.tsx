import { ArrowRight, ClipboardList, Network } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { DualTimeline } from "./DualTimeline";
import { EdgeBadges, EvidenceSummary, RelationActions, RelationEvidence } from "./RelationEvidence";
import { Loading, ranks, type Org, type Profile, useLoad } from "./recordUi";
import { comparisonUrl, edgeTone, type Edge, type GraphPerson, headlineEvidence, otherId, rules } from "./relationship";

export function ProfileRelations({ profile, edges, people, orgs, compare, refresh }: {
  profile: Profile; edges: Edge[]; people: GraphPerson[]; orgs: Org[];
  compare: string | null; refresh: () => void;
}) {
  const [tier, setTier] = useState("all");
  const [rule, setRule] = useState("");
  const filtered = edges.filter((edge) =>
    (tier === "all" || (tier === "confirmed" ? edge.manual_status === "confirmed" : String(edge.tier) === tier)) &&
    (!rule || edge.matched_rules.includes(rule)));
  const visible = filtered.filter((edge) => tier === "3" || edge.tier < 3 || edge.manual_status === "confirmed");
  const weak = filtered.filter((edge) => edge.tier === 3 && tier !== "3" && edge.manual_status !== "confirmed");
  const selected = visible[0] ?? weak[0];
  const peerId = compare && compare !== profile.id ? compare : selected && otherId(selected, profile.id);
  const current = edges.find((edge) => otherId(edge, profile.id) === peerId);
  const peer = useLoad<Profile>(peerId ? "/api/officials/" + encodeURIComponent(peerId) : null);
  const focusPair = [profile, ...people];

  function item(edge: Edge) {
    const id = otherId(edge, profile.id);
    const person = people.find((candidate) => candidate.id === id);
    const active = id === peerId;
    const strongest = headlineEvidence(edge);
    return <li className={"peer-card " + (active ? "active" : "")} key={id}>
      <Link className="peer-select" to={comparisonUrl(profile.id, id)} preventScrollReset aria-current={active ? "true" : undefined}>
        <div className="record-heading">
          <strong>{person?.name ?? "关联人物"}</strong>
          {edge.evidence.length > 0 && <b className={"numeric score " + edgeTone(edge)}>{edge.composite_score}分</b>}
        </div>
        <p className="muted">{[person?.current_title, person && ranks[person.highest_rank_level]].filter(Boolean).join(" · ")}</p>
      </Link>
      <EdgeBadges edge={edge} />
      {strongest && !active && <EvidenceSummary row={strongest} />}
      {active && <div className="mobile-evidence stack">
        <RelationEvidence edge={edge} people={focusPair} compact />
        <RelationActions key={id} edge={edge} refresh={refresh} />
        <Link className="text-action" to={"/officials/" + id}>看对方档案 <ArrowRight size={15} aria-hidden="true" /></Link>
      </div>}
    </li>;
  }
  const brief = current && headlineEvidence(current);
  const transfer = current?.evidence.find((row) => row.mode === "transfer");
  return <div className="profile-explore">
    <section className="panel peer-list" aria-label="关联人物">
      <header className="record-heading"><h2>关联线索</h2><span className="numeric muted">{edges.length} 人</span></header>
      {edges.length > 0 && <details className="peer-filter-box" open={window.matchMedia("(min-width: 769px)").matches || undefined}>
        <summary>筛选线索</summary>
        <div className="peer-filters">
        <label>线索层级<select value={tier} onChange={(event) => setTier(event.target.value)}>
          <option value="all">全部</option><option value="confirmed">人工确认</option>
          <option value="1">Tier 1 强关联</option><option value="2">Tier 2 中关联</option><option value="3">Tier 3 弱关联</option>
        </select></label>
        <label>时空规则<select value={rule} onChange={(event) => setRule(event.target.value)}>
          <option value="">全部规则</option>{Object.entries(rules).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></label>
      </div></details>}
      {!filtered.length && <p className="muted empty-peer-list">{edges.length ? "当前筛选没有匹配线索。" : "暂无可查看的关联线索。"}</p>}
      <ul>{visible.map(item)}</ul>
      {weak.length > 0 && <details className="weak-peers" open={weak.some((edge) => otherId(edge, profile.id) === peerId)}>
        <summary>弱关联线索（{weak.length}）</summary>
        <ul>{weak.map(item)}</ul>
      </details>}
    </section>
    {peerId && <section className="panel stack comparison-main">
      <Loading busy={peer.busy} error={peer.error} />
      {peer.data && <>
        <div className="record-heading">
          <h2>{profile.name} ↔ {peer.data.name}</h2>
          <Link className="text-action" to={"/graph?" + new URLSearchParams({ focus: profile.id, compare: peer.data.id })}>
            <Network size={16} aria-hidden="true" /> 查看图谱
          </Link>
        </div>
        <div className="comparison-brief">
          {current ? <><EdgeBadges edge={current} />
            {brief && <EvidenceSummary row={brief} />}
            {transfer && <EvidenceSummary row={transfer} />}
          </>
            : <p>暂无两人的关系证据，可比较现有履历。</p>}
        </div>
        <DualTimeline a={profile} b={peer.data} evidence={current?.evidence ?? []} orgs={orgs} />
        {current && <div className="comparison-evidence">
          <section className="stack">
            <h3><ClipboardList size={17} aria-hidden="true" /> 命中证据明细</h3>
            <RelationEvidence edge={current} people={[profile, peer.data]} />
          </section>
          <section className="stack">
            <h3>人工研判与操作</h3>
            <RelationActions key={peerId} edge={current} refresh={refresh} />
            <Link className="text-action" to={"/officials/" + peerId}>查看对方档案 <ArrowRight size={15} aria-hidden="true" /></Link>
          </section>
        </div>}
      </>}
    </section>}
  </div>;
}
