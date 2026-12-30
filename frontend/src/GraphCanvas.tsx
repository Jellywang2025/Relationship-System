import { EdgeEvent, Graph, NodeEvent, type GraphData, type IElementEvent } from "@antv/g6";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Focus, RotateCcw } from "lucide-react";
import { edgeKey, edgeTone, type Network } from "./relationship";

const palette = {
  confirmed: { stroke: "#0f766e", fill: "#bdf4ec" },
  strong: { stroke: "#b91c1c", fill: "#fee2e2" },
  medium: { stroke: "#a24d10", fill: "#ffedd5" },
  weak: { stroke: "#475569", fill: "#eef2f8" },
};
const brand = "#1b365d";

function graphData(network: Network, focus: string, width: number, height: number): GraphData {
  const count = network.nodes.length - 1;
  const tones = new Map<string, ReturnType<typeof edgeTone>>();
  for (const edge of network.edges) {
    for (const id of [edge.official_a_id, edge.official_b_id]) if (!tones.has(id)) tones.set(id, edgeTone(edge));
  }
  const compact = width < 500;
  const scale = Math.min(width / 2 - 29, height / 2 - 48);
  const nodes = network.nodes.map((person, index) => {
    const center = person.id === focus;
    const offset = index - 1;
    const inner = count > 11 && offset < Math.ceil(count / 3);
    const innerCount = count > 11 ? Math.ceil(count / 3) : 0;
    const outerAngle = count === 2 ? 4.1 : 2 * Math.PI;
    const angle = -2.42 + (inner ? 2 * Math.PI * offset / innerCount : outerAngle * (offset - innerCount) / Math.max(1, count - innerCount));
    const distance = scale * (inner ? .56 : .88);
    const color = palette[tones.get(person.id) ?? "weak"];
    return {
      id: person.id,
      style: {
        x: width / 2 + (center ? 0 : Math.cos(angle) * distance),
        y: height / 2 + (center ? 0 : Math.sin(angle) * distance),
        size: center ? (compact ? 63 : 80) : count > 20 ? 38 : compact ? 46 : 58,
        lineWidth: center ? 3 : person.highest_rank_level >= 7 ? 2.4 : 1.7, stroke: center ? brand : color.stroke,
        fill: center ? brand : color.fill,
        labelText: person.name, labelPlacement: "center" as const,
        labelFill: center ? "#fff" : "#191c1e", labelFontWeight: 700, labelFontSize: compact ? 11 : 13,
        labelMaxWidth: center ? 65 : 48,
        badges: [
          ...(!compact && count <= 10 && person.current_title ? [{
            text: person.current_title.length > 12 ? person.current_title.slice(0, 11) + "…" : person.current_title,
            placement: "bottom" as const, fontSize: 10, fill: brand, backgroundFill: "#fff",
            backgroundStroke: "#c5d0df", backgroundLineWidth: 1,
          }] : []),
          ...(person.current_status === "investigated" ? [{
            text: "落马", placement: "right-top" as const, fontSize: 10, fill: "#fff", backgroundFill: "#b91c1c",
          }] : []),
        ],
      },
    };
  });
  return {
    nodes,
    edges: network.edges.map((edge) => {
      const solid = edge.manual_status === "confirmed";
      const direct = edge.official_a_id === focus || edge.official_b_id === focus;
      return {
        id: edgeKey(edge), source: edge.official_a_id, target: edge.official_b_id,
        // 弯开外围连线，防止它盖住两端与焦点之间的直连。
        type: direct ? "line" : "quadratic",
        style: {
          curveOffset: direct ? 0 : 54,
          stroke: palette[edgeTone(edge)].stroke, lineDash: solid ? [] : [5, 4], lineWidth: 2,
          halo: true, haloStroke: palette[edgeTone(edge)].stroke,
          haloLineWidth: 16, haloLineDash: [], haloStrokeOpacity: 0, haloPointerEvents: "stroke",
          endArrow: edge.direction === "a_to_b", startArrow: edge.direction === "b_to_a",
          labelText: !compact && network.edges.length < 12 ? solid ? "已确认" : edge.composite_score + "分" : "",
          labelBackground: true, labelBackgroundFill: "#fff", labelBackgroundRadius: 8,
          labelFill: palette[edgeTone(edge)].stroke, labelFontSize: 11, labelAutoRotate: false,
        },
      };
    }),
  };
}

export default function GraphCanvas({ network, focus, selected, select, refocus }: {
  network: Network; focus: string; selected?: string; select: (key: string) => void; refocus: (id: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<Graph | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  const [reset, setReset] = useState(0);
  const choose = useEffectEvent(select);
  const changeFocus = useEffectEvent(refocus);

  useEffect(() => {
    const host = container.current;
    if (!host) return;
    setReady(false);
    setError(false);
    const graph = new Graph({
      container: host,
      width: host.clientWidth, height: host.clientHeight,
      animation: false,
      data: graphData(network, focus, host.clientWidth, host.clientHeight),
      behaviors: ["drag-canvas", "zoom-canvas", "drag-element"],
      edge: { state: { selected: { lineWidth: 3.5, haloStrokeOpacity: .18 } } },
    });
    instance.current = graph;
    graph.on(EdgeEvent.CLICK, (event: IElementEvent) => choose(event.target.id));
    graph.on(NodeEvent.CLICK, (event: IElementEvent) => changeFocus(event.target.id));
    let width = host.clientWidth;
    let height = host.clientHeight;
    const resize = new ResizeObserver(() => {
      if (!graph.destroyed && (width !== host.clientWidth || height !== host.clientHeight)) {
        width = host.clientWidth;
        height = host.clientHeight;
        graph.resize(width, height);
        void graph.fitView({}, false);
      }
    });
    void graph.render().then(() => {
      if (graph.destroyed) return;
      setReady(true);
      resize.observe(host);
    }).catch(() => { if (!graph.destroyed) setError(true); });
    return () => {
      resize.disconnect();
      instance.current = null;
      graph.destroy();
    };
  }, [network, focus, reset]);

  useEffect(() => {
    const graph = instance.current;
    if (!graph || !ready) return;
    const states = Object.fromEntries(network.edges.map((edge) => {
      const key = edgeKey(edge);
      return [key, key === selected ? ["selected"] : []];
    }));
    void graph.setElementState(states, false).catch(() => {});
  }, [network, ready, selected]);

  return <div className="graph-viewport">
    <div ref={container} className="graph-canvas" role="img" aria-label="关系网络画布" aria-busy={!ready && !error} />
    <div className="graph-tools records-controls">
      <button type="button" className="button secondary" disabled={!ready} onClick={() => void instance.current?.fitView({}, false)}>
        <Focus size={16} aria-hidden="true" /> 适应画布
      </button>
      <button type="button" className="button secondary" onClick={() => setReset((value) => value + 1)}>
        <RotateCcw size={16} aria-hidden="true" /> 重置布局
      </button>
    </div>
    {error && <p role="alert" className="graph-error">图谱绘制失败，可重置布局或从下方选择关系。</p>}
  </div>;
}
