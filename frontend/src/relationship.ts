import type { Person, Relation } from "./recordUi";

export type GraphPerson = Pick<Person, "id" | "name" | "current_title" | "highest_rank_level" | "current_status">;
type Citation = { id: string | null; url: string | null; quote: string | null };

export type Evidence = {
  rule: string;
  start_ym: number | null;
  end_ym: number | null;
  overlap_months: number | null;
  org_name: string | null;
  region_name: string | null;
  official_a_title: string | null;
  official_b_title: string | null;
  official_a_rank_level: number | null;
  official_b_rank_level: number | null;
  official_a_tenure_id: string | null;
  official_b_tenure_id: string | null;
  official_a_source?: Citation;
  official_b_source?: Citation;
  follow_lag_months: number | null;
  is_fuzzy_edge: boolean;
  precision_note: string | null;
  mode?: "transfer" | "promotion";
  leader_id?: string;
  follower_id?: string;
  prior_tenure_ids?: string[];
};

export type Edge = {
  official_a_id: string;
  official_b_id: string;
  tier: number;
  composite_score: number;
  matched_rules: string[];
  evidence: Evidence[];
  manual_status: string | null;
  manual_relations: Relation[];
  direction: Relation["direction"];
};

export type Network = { nodes: GraphPerson[]; edges: Edge[] };
export type RelationSummary = Network & { total: number; confirmed: number };
export type Path = Network;

export const rules: Record<string, string> = {
  SECRETARY_AIDE: "疑似秘书／核心幕僚",
  FOLLOW_PROMOTION: "调动与升迁跟随",
  CO_ORG_TEAM: "同单位／班子共事",
  CO_REGION: "同地域跨部门",
  BACKGROUND_LINK: "同校／同乡背景",
};

export const tiers: Record<number, string> = { 1: "Tier 1 强关联", 2: "Tier 2 中关联", 3: "Tier 3 弱关联" };

export function otherId(edge: Edge, id: string) {
  return edge.official_a_id === id ? edge.official_b_id : edge.official_a_id;
}

export function edgeKey(edge: Edge) {
  return edge.official_a_id + "/" + edge.official_b_id;
}

export function comparisonUrl(a: string, b: string) {
  return "/officials/" + a + "?" + new URLSearchParams({ compare: b });
}

export function monthIndex(ym: number) {
  return Math.floor(ym / 100) * 12 + (ym % 100 || 1) - 1;
}

export function monthLabel(ym: number | null) {
  return ym === null ? "不明" : String(Math.floor(ym / 100)) + "." + String(ym % 100).padStart(2, "0");
}

export function evidenceRange(row: Evidence) {
  if (row.start_ym === null || row.end_ym === null) return "";
  const start = monthLabel(row.start_ym);
  return row.start_ym === row.end_ym ? start : start + "–" + monthLabel(row.end_ym);
}

export function headlineEvidence(edge: Edge) {
  return edge.evidence.find((row) => row.rule === "SECRETARY_AIDE") ??
    edge.evidence.find((row) => row.rule === "CO_ORG_TEAM") ?? edge.evidence[0];
}

export function edgeTone(edge: Edge) {
  if (edge.manual_status === "confirmed") return "confirmed";
  if (edge.tier === 1) return "strong";
  if (edge.tier === 2) return "medium";
  return "weak";
}

export function edgeCaption(edge: Edge) {
  return edge.manual_status === "confirmed" ? "人工确认" : edge.matched_rules.map((rule) => rules[rule]).join(" · ") || tiers[edge.tier];
}
