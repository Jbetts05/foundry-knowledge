import { useMemo } from "react";
import type cytoscape from "cytoscape";
import { useArtifact } from "../lib/api";
import { fmtInt, typeColor } from "../lib/format";
import { predicateCoverage } from "../lib/graph";
import { href } from "../lib/router";
import { useSummary } from "../lib/useGraph";
import type { GraphSummary, OntologyArtifact, OntologyRelation } from "../types";
import { CyGraph, baseStyle } from "../components/CyGraph";
import { JsonView } from "../components/JsonView";
import { Badge, Disclosure, Load, PageHead, Panel, TypeChip } from "../components/ui";

function classPositions(names: string[]): Record<string, { x: number; y: number }> {
  const pos: Record<string, { x: number; y: number }> = {};
  if (names.length <= 4) {
    names.forEach((n, i) => (pos[n] = { x: (i % 2) * 340, y: Math.floor(i / 2) * 230 }));
  } else {
    names.forEach((n, i) => {
      const a = (2 * Math.PI * i) / names.length - Math.PI / 2;
      pos[n] = { x: 220 * Math.cos(a), y: 220 * Math.sin(a) };
    });
  }
  return pos;
}

function Extracted({ n }: { n?: { triples: number; distinct: number } }) {
  if (!n) return <Badge tone="ochre">never extracted</Badge>;
  return (
    <span className="num" title={`${n.triples} triples, ${n.distinct} distinct edges`}>
      {fmtInt(n.triples)}
      <span className="muted"> / {fmtInt(n.distinct)}</span>
    </span>
  );
}

export function Ontology() {
  const ontology = useArtifact<OntologyArtifact>("ontology.json");
  const summary = useSummary();
  const s = summary.status === "ok" ? summary.data : null;

  return (
    <>
      <PageHead
        title="Ontology"
        lede={
          <>
            The ontology is a small OWL file (<code className="inline-code">ontology/earnings-v1.jsonld</code>) naming the kinds
            of things and relations that matter in an earnings call. Azure AI Search&rsquo;s{" "}
            <code className="inline-code">TripleExtractionSkill</code> hands it to the chat model with every chunk, so the
            model extracts only these entity types and relationships instead of inventing its own vocabulary. Comments
            matter: they are the model&rsquo;s only definition of each term.
          </>
        }
      />
      <Load value={ontology} what="ontology.json" script="04_ontology">
        {(o) => <OntologyBody o={o} summary={s} />}
      </Load>
    </>
  );
}

function OntologyBody({ o, summary }: { o: OntologyArtifact; summary: GraphSummary | null }) {
  const classes = o.summary?.classes ?? [];
  const rels = o.summary?.relationships ?? [];
  const attrs = o.summary?.attributes ?? [];
  const cov = predicateCoverage(summary, o);
  const byType = summary?.byType ?? {};

  const elements = useMemo<cytoscape.ElementDefinition[]>(() => {
    const pos = classPositions(classes.map((c) => c.name));
    const nodes = classes.map((c) => ({
      data: { id: c.name, label: c.name, color: typeColor(c.name), size: 46, tip: c.comment },
      position: pos[c.name],
    }));
    const known = new Set(classes.map((c) => c.name));
    const edges = rels
      .filter((r) => known.has(r.domain) && known.has(r.range))
      .map((r) => {
        const n = cov.extracted.get(r.name);
        return {
          data: {
            id: `rel:${r.name}`,
            source: r.domain,
            target: r.range,
            label: r.name,
            width: n ? Math.min(6, 1.2 + Math.log10(1 + n.triples) * 1.6) : 1.2,
          },
          classes: n ? "" : "unused",
        };
      });
    return [...nodes, ...edges];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [o, summary]);

  const style = useMemo(
    () =>
      [
        ...baseStyle({ edgeLabels: true }),
        { selector: "node", style: { "font-size": 12, "font-weight": 600, "text-valign": "center", "text-halign": "center", color: "#1B2430", "background-color": "#FFFFFF", "border-color": "data(color)", "border-width": 2, "text-outline-width": 0, "text-margin-y": 0, width: 124, height: 38, shape: "round-rectangle" } },
        { selector: "edge", style: { "font-size": 10, color: "#1B2430", "control-point-step-size": 46, "loop-sweep": "60deg" } },
        { selector: "edge.unused", style: { "line-style": "dashed", "line-color": "#B7791F", "target-arrow-color": "#B7791F", color: "#8A5A12" } },
      ] as cytoscape.StylesheetJson,
    [],
  );

  const relRow = (r: OntologyRelation) => (
    <tr key={r.name}>
      <td>
        <TypeChip type={r.domain} />
      </td>
      <td>
        <span className="rel-name">{r.name}</span>
      </td>
      <td>{r.range === "string" || r.range.startsWith("xsd:") ? <span className="literal-chip">text value</span> : <TypeChip type={r.range} />}</td>
      <td className="num right">
        <Extracted n={cov.extracted.get(r.name)} />
      </td>
      <td className="comment">
        {r.comment}
        {o.purpose?.[r.name] && <span className="purpose">Why it is here: {o.purpose[r.name]}</span>}
      </td>
    </tr>
  );

  return (
    <div className="stack">
      <div className="grid-ontology">
        <Panel title="Classes" meta={`${classes.length} entity types`}>
          <ul className="class-list">
            {classes.map((c) => (
              <li key={c.name}>
                <TypeChip type={c.name} />
                <p>{c.comment}</p>
                <span className="num class-count" title="Entities of this type in the graph">
                  {byType[c.name] !== undefined ? fmtInt(byType[c.name]) : <Badge tone="ochre">none yet</Badge>}
                </span>
              </li>
            ))}
          </ul>
        </Panel>

        <Panel title="Class diagram" meta="dashed = declared but never extracted" flush>
          <CyGraph
            elements={elements}
            stylesheet={style}
            layout={{ name: "preset", fit: true, padding: 56 } as cytoscape.LayoutOptions}
            height={400}
            label="Ontology classes and relationships"
          />
        </Panel>
      </div>

      <Panel title="Relationships" meta="domain → relationship → range · triples / distinct edges" flush>
        <div className="table-scroll">
          <table className="table rel-table">
            <thead>
              <tr>
                <th>Domain</th>
                <th>Relationship</th>
                <th>Range</th>
                <th className="right">Extracted</th>
                <th>Definition</th>
              </tr>
            </thead>
            <tbody>{rels.map(relRow)}</tbody>
          </table>
        </div>
      </Panel>

      <Panel title="Attributes" meta="literal values stored on an entity" flush>
        <div className="table-scroll">
          <table className="table rel-table">
            <thead>
              <tr>
                <th>Domain</th>
                <th>Attribute</th>
                <th>Value</th>
                <th className="right">Extracted</th>
                <th>Definition</th>
              </tr>
            </thead>
            <tbody>{attrs.map(relRow)}</tbody>
          </table>
        </div>
      </Panel>

      <div className="grid-ontology">
        <Panel title="Vocabulary coverage">
          {summary ? (
            <div className="coverage-notes">
              <div>
                <h3 className="sub">Declared, never extracted</h3>
                {cov.unused.length ? (
                  <div className="chip-row">
                    {cov.unused.map((u) => (
                      <span key={u} className="rel-name warn">
                        {u}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="muted small">Every declared relationship was extracted at least once.</p>
                )}
                <p className="small muted">
                  The model found no sentence it judged to express these. That can mean the corpus rarely says it, or that
                  the comment is too vague to recognise. Sharpening a comment and re-running step 05 is a cheap experiment.
                </p>
              </div>
              <div>
                <h3 className="sub">Extracted, not in the ontology</h3>
                {cov.off.length ? (
                  <div className="chip-row">
                    {cov.off.map((u) => (
                      <span key={u} className="rel-name">
                        {u}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="muted small">None: the extractor stayed inside the vocabulary.</p>
                )}
              </div>
              <p className="small">
                <a href={href("entities")}>Browse the extracted entities</a> or <a href={href("graph")}>see the whole graph</a>.
              </p>
            </div>
          ) : (
            <p className="muted small">
              Coverage appears once <code className="inline-code">scripts/06_explore_graph.py</code> has exported the graph summary.
            </p>
          )}
        </Panel>

        <Panel title="JSON-LD document" meta={o.file ? <span className="num">{o.file}</span> : undefined}>
          <Disclosure summary="Show the ontology exactly as the skill receives it">
            <JsonView data={o.document ?? o} openDepth={2} maxHeight={460} />
          </Disclosure>
        </Panel>
      </div>
    </div>
  );
}
