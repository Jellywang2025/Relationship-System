import { describe, expect, it } from "vitest";
import { visibleGraph } from "./GraphPage";
import type { Edge, GraphPerson } from "./relationship";

describe("图谱画布的显示上限", () => {
  it("按证据顺序保留优先直连，再分配剩余位置给次级邻居", () => {
    const node = (id: string): GraphPerson => ({
      id, name: id, current_title: null, highest_rank_level: 0, current_status: "unknown",
    });
    const edge = (a: string, b: string, score: number): Edge => ({
      official_a_id: a, official_b_id: b, tier: 1, composite_score: score, matched_rules: [],
      evidence: [], manual_status: null, manual_relations: [], direction: "undirected",
    });
    const peers = Array.from({ length: 65 }, (_, index) => `peer-${index}`);
    const ranked = [edge("focus", "peer-64", 95), edge("peer-64", "outer", 90),
      ...peers.slice(0, 64).map((id) => edge("focus", id, 65))];
    const result = visibleGraph({
      nodes: ["focus", ...peers, "outer"].map(node), edges: ranked,
    }, "focus");
    expect(result.nodes.map(({ id }) => id)).toEqual(["focus", "peer-64", ...peers.slice(0, 62)]);
    expect(result.edges).toEqual([ranked[0], ...ranked.slice(2, 64)]);
    const small = visibleGraph({
      nodes: ["focus", "peer-0", "peer-64", "outer"].map(node),
      edges: ranked.slice(0, 3),
    }, "focus");
    expect(small.nodes.map(({ id }) => id)).toEqual(["focus", "peer-64", "peer-0", "outer"]);
    expect(small.edges).toHaveLength(3);
  });
});
