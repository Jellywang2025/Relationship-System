import { Check, CircleOff } from "lucide-react";
import { Link } from "react-router-dom";
import { safeLink } from "./Research";
import { ranks, label, relationStatuses, relationTypes, saveRecord, useAction } from "./recordUi";
import { evidenceRange, type Edge, type Evidence, type GraphPerson, edgeTone, rules, tiers } from "./relationship";

export function EdgeBadges({ edge }: { edge: Edge }) {
  return <div className="records-controls">
    {edge.manual_status && <span className={"relation-tag " + edgeTone(edge)}>{label(relationStatuses, edge.manual_status)}</span>}
    {edge.evidence.length > 0 && <span className={"relation-tag " + edgeTone(edge)}>{tiers[edge.tier]}</span>}
    {edge.matched_rules.map((rule) => <span className={"relation-tag " + (
      rule === "CO_ORG_TEAM" ? "team" : rule === "CO_REGION" ? "medium" : rule === "BACKGROUND_LINK" ? "weak" : "strong"
    )} key={rule}>{rules[rule]}</span>)}
  </div>;
}

export function EvidenceSummary({ row }: { row: Evidence }) {
  return <span className="evidence-line">
    <strong className="numeric">{evidenceRange(row)}</strong>
    {row.region_name && row.region_name !== row.org_name && <span>{row.region_name}</span>}
    {row.org_name && <span>{row.org_name}</span>}
    {row.overlap_months !== null && <strong className="numeric strong-text">重合 {row.overlap_months} 个月</strong>}
    {row.follow_lag_months !== null && <strong className="numeric strong-text">
      {row.follow_lag_months === 0 ? "同月变动" : "间隔 " + row.follow_lag_months + " 个月"}
    </strong>}
  </span>;
}

export function RelationEvidence({ edge, people, compact = false }: { edge: Edge; people: GraphPerson[]; compact?: boolean }) {
  const name = (id: string) => people.find((person) => person.id === id)?.name ?? "关联人物";
  function priority(row: Evidence) {
    if (row.rule === "SECRETARY_AIDE") return 0;
    if (row.mode === "transfer") return 1;
    if (row.rule === "CO_ORG_TEAM") return 2;
    return 3;
  }
  const rows = [...edge.evidence].sort((a, b) => priority(a) - priority(b));
  const show = compact ? 2 : rows.length;
  function card(row: Evidence, index: number) {
    const sameMonth = row.follow_lag_months === 0;
    function party(id: string) {
      const role = id === edge.official_a_id ? row.official_a_title : row.official_b_title;
      return compact && role ? `${name(id)} · ${role}` : name(id);
    }
    let title = rules[row.rule];
    if (row.mode === "transfer") title = "异地跟随调动";
    if (row.mode === "promotion") title = sameMonth ? "同月共事与升迁" : "共事后升迁";
    return <article className={"evidence-card " + edgeTone(edge)} key={row.rule + index}>
      <div className="record-heading">
        <strong>{title}</strong>
      </div>
      <EvidenceSummary row={row} />
      {row.leader_id && row.follower_id && <p>{sameMonth
        ? `${party(row.leader_id)}（参照任职） · ${party(row.follower_id)}（关联任职）`
        : `${party(row.leader_id)} → ${party(row.follower_id)}`}</p>}
      {compact ? row.official_a_title && row.official_b_title && row.mode !== "transfer" &&
        <p>{name(edge.official_a_id)} · {row.official_a_title} ↔ {name(edge.official_b_id)} · {row.official_b_title}</p> :
        (["a", "b"] as const).map((side) => {
        const id = edge[`official_${side}_id`];
        const title = row[`official_${side}_title`];
        const rank = row[`official_${side}_rank_level`];
        const source = row[`official_${side}_source`];
        const url = safeLink(source?.url ?? null);
        return <div className="evidence-person" key={id}>
          {title && <p>{name(id)}：{title}{rank ? ` · ${ranks[rank]}` : ""}</p>}
          {source && <details>
            <summary>{name(id)}的履历出处</summary>
            {source.quote && <blockquote>{source.quote}</blockquote>}
            {source.id && <Link className="record-link" to={`/officials/${id}?view=sources#source-${source.id}`}>查看原始资料</Link>}
            {url && <a className="record-link" href={url} target="_blank" rel="noreferrer">打开来源网页</a>}
          </details>}
        </div>;
      })}
      {row.precision_note && <p className="medium-text">{row.precision_note}</p>}
    </article>;
  }
  return <div className="evidence-items">
    {rows.slice(0, show).map(card)}
    {rows.length > show && <details className="extra-evidence">
      <summary>查看更多证据（{rows.length - show}）</summary>
      <div className="evidence-items">{rows.slice(show).map(card)}</div>
    </details>}
    {edge.manual_relations.map((relation) => <article className="evidence-card confirmed" key={relation.id}>
      <strong>{label(relationStatuses, relation.status)} · {label(relationTypes, relation.relation_type)}</strong>
      <p>{relation.direction === "b_to_a" ? name(edge.official_b_id) + " → " + name(edge.official_a_id)
        : name(edge.official_a_id) + (relation.direction === "a_to_b" ? " → " : " ↔ ") + name(edge.official_b_id)}</p>
      {relation.note && <p className="preserve-lines">{relation.note}</p>}
    </article>)}
  </div>;
}

export function RelationActions({ edge, refresh }: { edge: Edge; refresh: () => void }) {
  const action = useAction();
  const existing = edge.manual_relations[0];
  function change(status: "confirmed" | "excluded") {
    if (status === "excluded" && !window.confirm("排除这对人物的推演线索？可在私有研判中恢复。")) return;
    void action.run(async () => {
      if (existing) {
        await saveRecord("/api/manual-relations/" + existing.id, { status }, "PATCH");
      } else {
        await saveRecord("/api/manual-relations", {
          official_a_id: edge.official_a_id, official_b_id: edge.official_b_id,
          relation_type: "other", direction: "undirected", status,
        });
      }
      refresh();
    }, status === "confirmed" ? "已确认关系" : "已排除线索");
  }
  return <div className="stack relation-actions">
    <div className="records-controls">
      {edge.manual_status !== "confirmed" && <button className="button primary" disabled={action.busy} type="button"
        onClick={() => change("confirmed")}><Check size={16} aria-hidden="true" /> 确认关系</button>}
      <button className="button secondary" disabled={action.busy} type="button"
        onClick={() => change("excluded")}><CircleOff size={16} aria-hidden="true" /> 排除误报</button>
    </div>
    {action.message}
  </div>;
}
