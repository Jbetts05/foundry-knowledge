import { useEffect, useRef, useState } from "react";
import type cytoscape from "cytoscape";

// Cytoscape is ~400 KB, so it is loaded on demand the first time a graph is drawn.
let libs: Promise<typeof cytoscape> | null = null;
function loadCytoscape(): Promise<typeof cytoscape> {
  libs ??= Promise.all([import("cytoscape"), import("cytoscape-fcose")]).then(([cy, fcose]) => {
    cy.default.use(fcose.default);
    return cy.default;
  });
  return libs;
}

export const FCOSE: cytoscape.LayoutOptions = {
  name: "fcose",
  quality: "default",
  randomize: true,
  animate: false,
  nodeRepulsion: () => 9000,
  idealEdgeLength: () => 80,
  nodeSeparation: 70,
  packComponents: true,
  padding: 24,
} as cytoscape.LayoutOptions;

const FONT = "Inter, system-ui, sans-serif";

export function baseStyle(options: { edgeLabels?: boolean; sparseLabels?: boolean } = {}): cytoscape.StylesheetJson {
  // sparseLabels: name only nodes flagged `major` (plus the hovered neighbourhood and focus) to keep big graphs legible.
  const sparse = options.sparseLabels
    ? [
        { selector: "node", style: { label: "" } },
        { selector: "node[?major], node.hood, node.focus, node:selected", style: { label: "data(label)" } },
      ]
    : [];
  return [
    {
      selector: "node",
      style: {
        "background-color": "data(color)",
        width: "data(size)",
        height: "data(size)",
        label: "data(label)",
        "font-family": FONT,
        "font-size": 10,
        "font-weight": 500,
        color: "#1B2430",
        "text-valign": "bottom",
        "text-margin-y": 3,
        "text-outline-color": "#FFFFFF",
        "text-outline-width": 2,
        "text-outline-opacity": 0.9,
        "min-zoomed-font-size": 7,
        "border-width": 1,
        "border-color": "#FFFFFF",
        "transition-property": "opacity",
        "transition-duration": 120,
      },
    },
    ...sparse,
    {
      selector: "edge",
      style: {
        width: "data(width)",
        "line-color": "#C9C2B2",
        "target-arrow-color": "#C9C2B2",
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.7,
        "curve-style": "bezier",
        "control-point-step-size": 28,
        opacity: 0.85,
        label: options.edgeLabels ? "data(label)" : "",
        "font-family": "JetBrains Mono, ui-monospace, monospace",
        "font-size": 9,
        color: "#5B6573",
        "text-rotation": "autorotate",
        "text-background-color": "#FFFFFF",
        "text-background-opacity": 0.9,
        "text-background-padding": "2px",
        "loop-direction": "-30deg",
        "loop-sweep": "50deg",
      },
    },
    { selector: "node.focus", style: { "border-width": 3, "border-color": "#B7791F" } },
    { selector: "node:selected", style: { "border-width": 3, "border-color": "#B7791F" } },
    { selector: "edge.hl", style: { "line-color": "#B11F4B", "target-arrow-color": "#B11F4B", opacity: 1, width: "mapData(width, 1, 6, 1.5, 6)", label: "data(label)", color: "#B11F4B" } },
    { selector: ".faded", style: { opacity: 0.12 } },
    { selector: "edge.faded", style: { label: "" } },
  ] as cytoscape.StylesheetJson;
}

interface Tip {
  x: number;
  y: number;
  title: string;
  sub?: string;
}

export function CyGraph({
  elements,
  stylesheet,
  layout = FCOSE,
  onNodeTap,
  focus,
  height = 420,
  className = "",
  label = "Graph",
}: {
  elements: cytoscape.ElementDefinition[];
  stylesheet?: cytoscape.StylesheetJson;
  layout?: cytoscape.LayoutOptions;
  onNodeTap?: (id: string) => void;
  focus?: string | null;
  height?: number | string;
  className?: string;
  label?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const tapRef = useRef(onNodeTap);
  tapRef.current = onNodeTap;
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [tip, setTip] = useState<Tip | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    loadCytoscape()
      .then((cy) => {
        if (cancelled || !host.current) return;
        cyRef.current?.destroy();
        const inst = cy({
          container: host.current,
          elements,
          style: stylesheet ?? baseStyle(),
          layout,
          minZoom: 0.15,
          maxZoom: 3,
          wheelSensitivity: 0.25,
          boxSelectionEnabled: false,
        });
        inst.on("mouseover", "node", (evt) => {
          const node = evt.target as cytoscape.NodeSingular;
          const hood = node.closedNeighborhood();
          inst.elements().not(hood).addClass("faded");
          hood.nodes().addClass("hood");
          node.connectedEdges().addClass("hl");
          const p = node.renderedPosition();
          setTip({ x: p.x, y: p.y, title: node.data("label") || node.id(), sub: node.data("tip") });
          if (tapRef.current) host.current?.classList.add("pointer");
        });
        inst.on("mouseout", "node", () => {
          inst.elements().removeClass("faded").removeClass("hl").removeClass("hood");
          setTip(null);
          host.current?.classList.remove("pointer");
        });
        inst.on("tap", "node", (evt) => tapRef.current?.((evt.target as cytoscape.NodeSingular).id()));
        inst.on("pan zoom", () => setTip(null));
        cyRef.current = inst;
        setState("ready");
        setVersion((v) => v + 1);
      })
      .catch(() => !cancelled && setState("error"));
    return () => {
      cancelled = true;
    };
    // Rebuild only when the element set changes; style/layout objects are treated as static.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [elements]);

  useEffect(() => () => cyRef.current?.destroy(), []);

  useEffect(() => {
    const cy = cyRef.current;
    if (cy && state === "ready") cy.style(stylesheet ?? baseStyle());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stylesheet]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || state !== "ready") return;
    cy.nodes().removeClass("focus");
    if (!focus) return;
    const node = cy.getElementById(focus);
    if (node.nonempty()) {
      node.addClass("focus");
      cy.animate({ center: { eles: node }, zoom: Math.max(cy.zoom(), 1.2) }, { duration: 300 });
    }
  }, [focus, state, version]);

  return (
    <div className={`cy-wrap ${className}`} style={{ height }}>
      <div ref={host} className="cy-host" role="img" aria-label={label} />
      {state === "loading" && <div className="cy-overlay">Laying out graph…</div>}
      {state === "error" && <div className="cy-overlay">The graph library failed to load.</div>}
      {state === "ready" && elements.length === 0 && <div className="cy-overlay">Nothing to draw with the current filters.</div>}
      {tip && (
        <div className="cy-tip" style={{ left: tip.x, top: tip.y }}>
          <strong>{tip.title}</strong>
          {tip.sub && <span>{tip.sub}</span>}
        </div>
      )}
      {state === "ready" && elements.length > 0 && (
        <div className="cy-tools">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => cyRef.current?.animate({ fit: { eles: cyRef.current.elements(), padding: 24 } }, { duration: 250 })}>
            Fit
          </button>
        </div>
      )}
    </div>
  );
}
