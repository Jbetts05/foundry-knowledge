import { useMemo, useState, type CSSProperties } from "react";
import type cytoscape from "cytoscape";
import { fmtInt, isAttributePredicate, isLiteralType, typeColor, typeLabel } from "../lib/format";
import { defaultMinDegree, type GraphModel } from "../lib/graph";
import { entityHref, navigate } from "../lib/router";
import { useGraph } from "../lib/useGraph";
import { baseStyle, CyGraph, FCOSE } from "../components/CyGraph";
import { Load, PageHead, TypeDot } from "../components/ui";

const MAX_NODES = 600;

export function GraphView({ query }: { query: URLSearchParams }) {
  const graph = useGraph();
  return (
    <>
      <PageHead
        title="Graph"
        lede={
          <>
            The whole entity graph, thinned to its best-connected nodes so the structure stays legible. Node size follows
            degree, colour follows type, and only the {NAMED_NODES} best-connected nodes carry names. Hover a node to
            isolate and name its neighbours; click it to open the entity.
          </>
        }
      />
      <Load value={graph} what="The entity graph" script="06_explore_graph">
        {(g) => <GraphBody g={g} initialFocus={query.get("focus")} />}
      </Load>
    </>
  );
}

function GraphBody({ g, initialFocus }: { g: GraphModel; initialFocus: string | null }) {
  const relPredicates = useMemo(() => g.predicates.filter((p) => !isAttributePredicate(p)), [g]);
  const thingTypes = useMemo(() => g.types.filter((t) => !isLiteralType(t)), [g]);
  const maxDegree = useMemo(() => g.entities.reduce((m, e) => Math.max(m, e.degree), 0), [g]);
  const initialMin = useMemo(() => {
    const base = defaultMinDegree(g.entities.filter((e) => !isLiteralType(e.type)), 150);
    const focused = initialFocus ? g.byId.get(initialFocus) : undefined;
    return focused ? Math.min(base, focused.degree) : base;
  }, [g, initialFocus]);

  const [types, setTypes] = useState<Set<string>>(() => new Set(thingTypes));
  const [preds, setPreds] = useState<Set<string>>(() => new Set(relPredicates));
  const [minDegree, setMinDegree] = useState(initialMin);
  const [labels, setLabels] = useState(false);
  const [search, setSearch] = useState("");
  const [focus, setFocus] = useState<string | null>(initialFocus && g.byId.has(initialFocus) ? initialFocus : null);

  const toggle = (set: Set<string>, value: string, apply: (s: Set<string>) => void) => {
    const next = new Set(set);
    if (next.has(value)) next.delete(value);
    else next.add(value);
    apply(next);
  };

  const { elements, nodeCount, edgeCount, capped } = useMemo(() => {
    let nodes = g.entities.filter((e) => types.has(e.type) && e.degree >= minDegree);
    const capped = nodes.length > MAX_NODES;
    if (capped) nodes = [...nodes].sort((a, b) => b.degree - a.degree).slice(0, MAX_NODES);
    const ids = new Set(nodes.map((n) => n.id));
    const merged = new Map<string, { source: string; target: string; preds: string[]; count: number }>();
    for (const e of g.edges) {
      if (!preds.has(e.predicate) || !ids.has(e.source) || !ids.has(e.target)) continue;
      const k = `${e.source}\u0000${e.target}`;
      const m = merged.get(k) ?? { source: e.source, target: e.target, preds: [], count: 0 };
      m.preds.push(e.predicate);
      m.count += e.count;
      merged.set(k, m);
    }
    const sizeScale = Math.max(1, Math.sqrt(maxDegree));
    const named = new Set([...nodes].sort((a, b) => b.degree - a.degree).slice(0, NAMED_NODES).map((n) => n.id));
    const elements: cytoscape.ElementDefinition[] = [
      ...nodes.map((n) => ({
        data: {
          id: n.id,
          label: n.name,
          major: named.has(n.id),
          color: typeColor(n.type),
          size: 10 + 34 * (Math.sqrt(n.degree) / sizeScale),
          tip: `${typeLabel(n.type)} · degree ${n.degree} · ${n.transcripts?.length ?? 0} calls`,
        },
      })),
      ...[...merged.values()].map((m, i) => ({
        data: { id: `e${i}`, source: m.source, target: m.target, label: m.preds.join(", "), width: Math.min(6, 1 + Math.log2(1 + m.count)) },
      })),
    ];
    return { elements, nodeCount: nodes.length, edgeCount: merged.size, capped };
  }, [g, types, preds, minDegree, maxDegree]);

  const suggestions = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (needle.length < 2) return [];
    return g.entities
      .filter((e) => !isLiteralType(e.type) && (e.name.toLowerCase().includes(needle) || e.aliases?.some((a) => a.toLowerCase().includes(needle))))
      .sort((a, b) => b.degree - a.degree)
      .slice(0, 8);
  }, [g, search]);

  const focusOn = (id: string) => {
    const e = g.byId.get(id);
    if (!e) return;
    if (!types.has(e.type)) setTypes(new Set([...types, e.type]));
    if (e.degree < minDegree) setMinDegree(e.degree);
    setFocus(id);
    setSearch("");
  };

  const focused = focus ? g.byId.get(focus) : undefined;
  const visibleFocus = focused && elements.some((el) => el.data.id === focus) ? focus : null;

  return (
    <div className="graph-layout">
      <aside className="graph-controls" aria-label="Graph filters">
        <div className="control">
          <label className="label" htmlFor="graph-search">
            Find a node
          </label>
          <div className="search-wrap">
            <input
              id="graph-search"
              type="search"
              className="input"
              placeholder="Name or alias"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && suggestions[0]) focusOn(suggestions[0].id);
              }}
              autoComplete="off"
            />
            {suggestions.length > 0 && (
              <ul className="suggest" role="listbox">
                {suggestions.map((s) => (
                  <li key={s.id}>
                    <button type="button" onClick={() => focusOn(s.id)}>
                      <TypeDot type={s.type} />
                      <span className="suggest-name">{s.name}</span>
                      <span className="num muted small">{s.degree}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {focused && (
            <div className="focus-card">
              <span>
                <TypeDot type={focused.type} />
                <a href={entityHref(focused.id)}>{focused.name}</a>
              </span>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setFocus(null)}>
                Clear
              </button>
            </div>
          )}
        </div>

        <div className="control">
          <label className="label" htmlFor="graph-degree">
            Minimum degree <span className="num control-value">{minDegree}</span>
          </label>
          <input
            id="graph-degree"
            type="range"
            min={1}
            max={Math.max(2, Math.min(maxDegree, 60))}
            value={minDegree}
            onChange={(e) => setMinDegree(Number(e.target.value))}
          />
          <p className="small muted">
            <span className="num">{fmtInt(nodeCount)}</span> nodes · <span className="num">{fmtInt(edgeCount)}</span> links shown of{" "}
            <span className="num">{fmtInt(g.entities.length)}</span> entities
            {capped && <> (capped at {MAX_NODES})</>}
          </p>
        </div>

        <fieldset className="control">
          <legend className="label">Entity types</legend>
          {g.types.map((t) => (
            <label key={t} className="check" style={{ "--c": typeColor(t) } as CSSProperties}>
              <input type="checkbox" checked={types.has(t)} onChange={() => toggle(types, t, setTypes)} />
              <TypeDot type={t} />
              <span>{typeLabel(t)}</span>
              <span className="num muted small">{fmtInt(g.entities.filter((e) => e.type === t).length)}</span>
            </label>
          ))}
        </fieldset>

        <fieldset className="control">
          <legend className="label">
            Relationships
            <span className="legend-actions">
              <button type="button" className="link-btn" onClick={() => setPreds(new Set(relPredicates))}>
                all
              </button>
              <button type="button" className="link-btn" onClick={() => setPreds(new Set())}>
                none
              </button>
            </span>
          </legend>
          {relPredicates.map((p) => (
            <label key={p} className="check">
              <input type="checkbox" checked={preds.has(p)} onChange={() => toggle(preds, p, setPreds)} />
              <span className="rel-name">{p}</span>
              <span className="num muted small">{fmtInt(g.edges.filter((e) => e.predicate === p).length)}</span>
            </label>
          ))}
        </fieldset>

        <label className="check">
          <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} />
          <span>Label links with their relationship</span>
        </label>
      </aside>

      <div className="graph-stage">
        <CyGraph
          elements={elements}
          stylesheet={labels ? LABELLED : PLAIN}
          layout={FCOSE}
          focus={visibleFocus}
          height="calc(100vh - 230px)"
          onNodeTap={(id) => navigate("entities", id)}
          label="Entity graph"
        />
      </div>
    </div>
  );
}

const PLAIN = baseStyle({ sparseLabels: true });
const LABELLED = baseStyle({ edgeLabels: true, sparseLabels: true });
const NAMED_NODES = 30;
