import { useMemo } from "react";
import type cytoscape from "cytoscape";
import { CyGraph, baseStyle } from "./CyGraph";
import { graphFromRows } from "../lib/gql";
import { typeColor, typeLabel } from "../lib/format";

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();

/** The slice of the entity graph one graph query returned, with the entities the answer named picked out. */
export function AnswerGraph({ gql, rows, answer }: { gql: string; rows: Record<string, unknown>[]; answer: string }) {
  const g = useMemo(() => graphFromRows(gql, rows), [gql, rows]);
  const text = ` ${norm(answer)} `;
  const used = useMemo(() => new Set(g.nodes.filter((n) => norm(n.label).length > 2 && text.includes(` ${norm(n.label)} `)).map((n) => n.id)), [g, text]);
  const big = g.nodes.length > 60;

  const elements = useMemo<cytoscape.ElementDefinition[]>(() => {
    const degree = new Map<string, number>();
    for (const e of g.edges) for (const id of [e.source, e.target]) degree.set(id, (degree.get(id) ?? 0) + 1);
    return [
      ...g.nodes.map((n) => ({
        data: {
          id: n.id,
          label: n.label,
          color: typeColor(n.type),
          size: Math.min(34, 14 + 3 * Math.sqrt(degree.get(n.id) ?? 0)) + (used.has(n.id) ? 6 : 0),
          major: used.has(n.id) || (degree.get(n.id) ?? 0) >= 6,
          tip: [typeLabel(n.type), used.has(n.id) ? "named in the answer" : "returned, not named in the answer", ...n.details.slice(0, 4)].join(" · "),
        },
        classes: used.has(n.id) ? "used" : "",
      })),
      ...g.edges.map((e) => ({ data: { id: e.id, source: e.source, target: e.target, label: e.rel, width: 1.5 } })),
    ];
  }, [g, used]);

  const stylesheet = useMemo(
    () =>
      [
        ...(baseStyle({ edgeLabels: !big, sparseLabels: big }) as cytoscape.StylesheetJsonBlock[]),
        { selector: "node.used", style: { "border-width": 3, "border-color": "#B7791F", "font-weight": 700 } },
        { selector: "node[!major]", style: { opacity: big ? 0.75 : 1 } },
      ] as cytoscape.StylesheetJson,
    [big],
  );

  if (!g.nodes.length) return null;
  const types = [...new Set(g.nodes.map((n) => n.type))];
  const rels = [...new Set(g.edges.map((e) => e.rel))];
  return (
    <figure className="answer-graph">
      <figcaption className="small">
        <span>
          <strong className="num">{g.nodes.length}</strong> entities and <strong className="num">{g.edges.length}</strong> relationships from{" "}
          <span className="num">{g.rows}</span> graph rows
          {used.size > 0 && (
            <>
              {" "}
              · <strong className="num">{used.size}</strong> named in the answer <span className="used-key" aria-hidden />
            </>
          )}
        </span>
        <span className="answer-graph-keys">
          {types.map((t) => (
            <span key={t} className="type-chip" style={{ "--c": typeColor(t) } as React.CSSProperties}>
              {typeLabel(t)}
            </span>
          ))}
          {rels.map((r) => (
            <code key={r} className="rel-chip">
              {r}
            </code>
          ))}
        </span>
      </figcaption>
      <CyGraph elements={elements} stylesheet={stylesheet} height={big ? 380 : 300} label="Entities and relationships the graph query returned" />
      {g.mappedRows < g.rows && (
        <p className="small muted">
          {g.rows - g.mappedRows} of {g.rows} rows could not be placed on the query&rsquo;s pattern; open &ldquo;GQL rows&rdquo; for the full table.
        </p>
      )}
    </figure>
  );
}
