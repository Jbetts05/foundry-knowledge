import { useMemo, useState, type CSSProperties } from "react";
import type cytoscape from "cytoscape";
import { useCorpus } from "../lib/corpus";
import { fmtInt, isAttributePredicate, isLiteralType, predicateLabel, sortTranscripts, typeColor, typeLabel, fiscalYear } from "../lib/format";
import { groupByPredicate, type GraphModel } from "../lib/graph";
import { entityHref, href, navigate } from "../lib/router";
import { useGraph, useSummary } from "../lib/useGraph";
import type { Edge, Entity, GraphSummary } from "../types";
import { CyGraph } from "../components/CyGraph";
import { EvidenceChips } from "../components/Evidence";
import { Badge, Load, PageHead, Panel, TypeChip, TypeDot } from "../components/ui";

type SortKey = "name" | "type" | "degree" | "mentions" | "transcripts";

const PAGE = 150;

export function Entities({ selected, query }: { selected: string | null; query: URLSearchParams }) {
  const graph = useGraph();
  const summary = useSummary();
  return (
    <>
      <PageHead
        title="Entities"
        lede={
          <>
            Every node the extractor created. Mentions that differ only in case or small spelling variations are merged
            into one entity during resolution; the merged spellings are kept as aliases. Select an entity to see each fact
            about it and the passage that fact came from.
          </>
        }
      />
      <Load value={graph} what="The entity graph (graph/entities.json, graph/edges.json)" script="06_explore_graph">
        {(g) => <EntitiesBody g={g} selected={selected} initialQuery={query.get("q") ?? ""} summary={summary.status === "ok" ? summary.data : null} />}
      </Load>
    </>
  );
}

function EntitiesBody({ g, selected, initialQuery, summary }: { g: GraphModel; selected: string | null; initialQuery: string; summary: GraphSummary | null }) {
  const [q, setQ] = useState(initialQuery);
  const [types, setTypes] = useState<Set<string>>(() => new Set(g.types.filter((t) => !isLiteralType(t))));
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "degree", dir: -1 });
  const [limit, setLimit] = useState(PAGE);

  const typeCounts = useMemo(() => {
    const m = new Map<string, number>();
    for (const e of g.entities) m.set(e.type, (m.get(e.type) ?? 0) + 1);
    return m;
  }, [g]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const list = g.entities.filter(
      (e) => types.has(e.type) && (!needle || e.name.toLowerCase().includes(needle) || e.aliases?.some((a) => a.toLowerCase().includes(needle))),
    );
    const val = (e: Entity): string | number =>
      sort.key === "name" ? e.name.toLowerCase() : sort.key === "type" ? e.type : sort.key === "transcripts" ? e.transcripts?.length ?? 0 : e[sort.key] ?? 0;
    return list.sort((a, b) => {
      const va = val(a);
      const vb = val(b);
      const c = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb));
      return c * sort.dir || a.name.localeCompare(b.name);
    });
  }, [g, q, types, sort]);

  const toggleType = (t: string) =>
    setTypes((cur) => {
      const next = new Set(cur);
      if (next.has(t)) next.delete(t);
      else next.add(t);
      return next;
    });

  const header = (key: SortKey, label: string, numeric = false) => (
    <th className={numeric ? "right" : ""} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button type="button" className="sort-btn" onClick={() => setSort((s) => ({ key, dir: s.key === key ? ((-s.dir) as 1 | -1) : numeric ? -1 : 1 }))}>
        {label}
        <span className="sort-ind" aria-hidden>
          {sort.key === key ? (sort.dir === 1 ? "↑" : "↓") : ""}
        </span>
      </button>
    </th>
  );

  const entity = selected ? g.byId.get(selected) : undefined;

  return (
    <div className="split">
      <div className="split-main">
        <div className="toolbar">
          <input
            type="search"
            className="input"
            placeholder="Search names and aliases"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setLimit(PAGE);
            }}
            aria-label="Search entities"
          />
          <div className="chip-row" role="group" aria-label="Filter by type">
            {g.types.map((t) => (
              <button
                key={t}
                type="button"
                className={types.has(t) ? "filter-chip on" : "filter-chip"}
                aria-pressed={types.has(t)}
                onClick={() => toggleType(t)}
                style={{ "--c": typeColor(t) } as CSSProperties}
              >
                <TypeDot type={t} />
                {typeLabel(t)}
                <span className="num">{typeCounts.get(t)}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="table-card">
          <table className="table entity-table">
            <thead>
              <tr>
                {header("name", "Name")}
                {header("type", "Type")}
                {header("degree", "Degree", true)}
                {header("mentions", "Mentions", true)}
                {header("transcripts", "Calls", true)}
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, limit).map((e) => (
                <tr key={e.id} className={e.id === selected ? "selected" : ""} onClick={() => navigate("entities", e.id)}>
                  <td>
                    <a href={entityHref(e.id)} className="entity-link" onClick={(ev) => ev.stopPropagation()}>
                      <TypeDot type={e.type} />
                      {e.name}
                    </a>
                    {e.aliases?.length > 1 && <span className="alias-count" title={e.aliases.join(", ")}>+{e.aliases.length - 1}</span>}
                  </td>
                  <td className="muted">{typeLabel(e.type)}</td>
                  <td className="num right">{fmtInt(e.degree)}</td>
                  <td className="num right">{fmtInt(e.mentions)}</td>
                  <td className="num right">{fmtInt(e.transcripts?.length ?? 0)}</td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted center pad">
                    No entities match. Clear the search or switch on more types.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <div className="table-foot">
            <span className="muted small">
              Showing {fmtInt(Math.min(limit, rows.length))} of {fmtInt(rows.length)} matching · {fmtInt(g.entities.length)} total
            </span>
            {rows.length > limit && (
              <button type="button" className="btn btn-sm" onClick={() => setLimit(limit + PAGE)}>
                Show {fmtInt(Math.min(PAGE, rows.length - limit))} more
              </button>
            )}
          </div>
        </div>
      </div>
      <aside className="split-side" aria-label="Entity detail">
        {entity ? (
          <EntityDetail key={entity.id} e={entity} g={g} />
        ) : selected ? (
          <Panel title="Not found">
            <p className="muted">
              No entity with id <code className="inline-code">{selected}</code>. The graph may have been rebuilt since this link
              was made; entity ids change when it is.
            </p>
          </Panel>
        ) : (
          <ResolutionNotes summary={summary} g={g} />
        )}
      </aside>
    </div>
  );
}

function ResolutionNotes({ summary, g }: { summary: GraphSummary | null; g: GraphModel }) {
  const withAliases = g.entities.filter((e) => (e.aliases?.length ?? 0) > 1).sort((a, b) => b.aliases.length - a.aliases.length);
  const split = summary?.splitNames ?? [];
  return (
    <Panel title="Entity resolution">
      <p className="small">
        The extractor sees one chunk at a time, so &ldquo;Satya Nadella&rdquo;, &ldquo;SATYA NADELLA&rdquo; and &ldquo;Satya&rdquo; arrive
        as separate mentions. Resolution folds mentions with the same type and a near-identical name into one node and keeps
        the spellings as aliases. Select any row to open it.
      </p>
      <dl className="kv">
        {typeof summary?.mergedNodes === "number" && (
          <div>
            <dt>nodes merged</dt>
            <dd className="num">{fmtInt(summary.mergedNodes)}</dd>
          </div>
        )}
        <div>
          <dt>entities with aliases</dt>
          <dd className="num">{fmtInt(withAliases.length)}</dd>
        </div>
        <div>
          <dt>near-duplicates left apart</dt>
          <dd className="num">{fmtInt(split.length)}</dd>
        </div>
      </dl>
      {withAliases.length > 0 && (
        <>
          <h3 className="sub">Most-merged entities</h3>
          <ul className="plain-list">
            {withAliases.slice(0, 6).map((e) => (
              <li key={e.id}>
                <a href={entityHref(e.id)}>{e.name}</a>
                <span className="muted small"> · {e.aliases.filter((a) => a !== e.name).join(" · ")}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {split.length > 0 && (
        <>
          <h3 className="sub">Similar names that were not merged</h3>
          <p className="small muted">These pairs look alike but stayed separate nodes. Some are real duplicates; that is a limit of string-based resolution.</p>
          <ul className="plain-list">
            {split.slice(0, 12).map((p, i) => (
              <li key={i}>
                {p.ids.map((id, j) => (
                  <span key={id}>
                    {j > 0 && <span className="muted"> vs </span>}
                    <a href={entityHref(id)}>{p.names[j]}</a>
                  </span>
                ))}
                <span className="muted small num"> · {(p.similarity * 100).toFixed(0)}% similar</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}

function Timeline({ present }: { present: string[] }) {
  const corpus = useCorpus();
  const all = sortTranscripts([...corpus.all, ...present]);
  const set = new Set(present);
  const processed = new Set(corpus.processed);
  if (!all.length) return null;
  const first = all.find((t) => set.has(t));
  const last = [...all].reverse().find((t) => set.has(t));
  return (
    <div className="timeline">
      <div className="timeline-cells" role="img" aria-label={`Appears in ${present.length} of ${all.length} calls`}>
        {all.map((t, i) => {
          const newYear = i === 0 || fiscalYear(all[i - 1]) !== fiscalYear(t);
          return (
            <span
              key={t}
              className={["tl-cell", set.has(t) ? "on" : processed.has(t) ? "" : "unbuilt", newYear ? "year" : ""].join(" ")}
              title={`${t}${set.has(t) ? ": mentioned" : processed.has(t) ? ": not mentioned" : ": not in the graph build yet"}`}
            />
          );
        })}
      </div>
      <div className="timeline-axis small muted">
        <span className="num">{all[0]}</span>
        <span>
          {first ? (
            <>
              first <span className="num">{first}</span> · last <span className="num">{last}</span>
            </>
          ) : (
            "no calls recorded"
          )}
        </span>
        <span className="num">{all[all.length - 1]}</span>
      </div>
    </div>
  );
}

function EgoGraph({ e, g }: { e: Entity; g: GraphModel }) {
  const elements = useMemo<cytoscape.ElementDefinition[]>(() => {
    const edges = [...(g.out.get(e.id) ?? []), ...(g.inc.get(e.id) ?? [])].filter((x) => !isAttributePredicate(x.predicate));
    const weight = new Map<string, number>();
    for (const x of edges) {
      const other = x.source === e.id ? x.target : x.source;
      weight.set(other, (weight.get(other) ?? 0) + x.count);
    }
    const keep = new Set([...weight.entries()].sort((a, b) => b[1] - a[1]).slice(0, 40).map(([id]) => id));
    keep.add(e.id);
    const nodes = [...keep]
      .map((id) => g.byId.get(id))
      .filter((n): n is Entity => !!n && !isLiteralType(n.type))
      .map((n) => ({
        data: {
          id: n.id,
          label: n.name,
          color: typeColor(n.type),
          size: n.id === e.id ? 30 : 12 + Math.min(14, Math.sqrt(n.degree) * 2.5),
          tip: `${typeLabel(n.type)} · degree ${n.degree}`,
        },
        classes: n.id === e.id ? "focus" : "",
      }));
    const ids = new Set(nodes.map((n) => n.data.id));
    const links = edges
      .filter((x) => ids.has(x.source) && ids.has(x.target))
      .map((x, i) => ({ data: { id: `e${i}`, source: x.source, target: x.target, label: x.predicate, width: Math.min(5, 1 + Math.log2(1 + x.count)) } }));
    return [...nodes, ...links];
  }, [e, g]);

  if (elements.length <= 1) return <p className="muted small">No relationships to draw.</p>;
  return <CyGraph elements={elements} height={300} onNodeTap={(id) => id !== e.id && navigate("entities", id)} label={`Relationships around ${e.name}`} />;
}

function RelationGroups({ e, g, edges, direction }: { e: Entity; g: GraphModel; edges: Edge[]; direction: "out" | "in" }) {
  const groups = groupByPredicate(edges.filter((x) => !isAttributePredicate(x.predicate)));
  if (!groups.length) return <p className="muted small">None.</p>;
  const myTerms = [e.name, ...(e.aliases ?? [])];
  return (
    <div className="rel-groups">
      {groups.map(([pred, list]) => (
        <div key={pred} className="rel-group">
          <h4>
            {direction === "in" && <span className="arrow">←</span>}
            <span className="rel-name">{pred}</span>
            {direction === "out" && <span className="arrow">→</span>}
            <span className="muted num small">{list.length}</span>
          </h4>
          <ul>
            {list.map((x) => {
              const otherId = direction === "out" ? x.target : x.source;
              const other = g.byId.get(otherId);
              const terms = [...myTerms, ...(other ? [other.name, ...(other.aliases ?? [])] : [])];
              return (
                <li key={`${x.source}|${x.predicate}|${x.target}`} className="rel-item">
                  <div className="rel-line">
                    {other ? (
                      <a href={entityHref(other.id)} className="entity-link">
                        <TypeDot type={other.type} />
                        {other.name}
                      </a>
                    ) : (
                      <span className="muted">{otherId}</span>
                    )}
                    <span className="muted small num" title="Times this triple was extracted">
                      ×{x.count}
                    </span>
                    <span className="muted small num">{sortTranscripts(x.transcripts ?? []).join(" ")}</span>
                  </div>
                  <EvidenceChips keys={x.evidence ?? []} terms={terms} total={x.count} compact />
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

function EntityDetail({ e, g }: { e: Entity; g: GraphModel }) {
  const out = g.out.get(e.id) ?? [];
  const inc = g.inc.get(e.id) ?? [];
  const attrs = g.attributes.get(e.id) ?? {};
  const attrEdges = out.filter((x) => isAttributePredicate(x.predicate));
  const aliases = (e.aliases ?? []).filter((a) => a !== e.name);
  const literal = isLiteralType(e.type);

  return (
    <div className="detail">
      <div className="detail-head">
        <TypeChip type={e.type} />
        <h2>{e.name}</h2>
        <p className="detail-id num" title="Graph node id">
          {e.id}
        </p>
        <div className="detail-stats">
          <span>
            <span className="num">{fmtInt(e.degree)}</span> relationships
          </span>
          <span>
            <span className="num">{fmtInt(e.mentions)}</span> mentions
          </span>
          <span>
            <span className="num">{fmtInt(e.transcripts?.length ?? 0)}</span> calls
          </span>
          {!literal && (
            <a className="btn btn-ghost btn-sm" href={`${href("graph")}?focus=${encodeURIComponent(e.id)}`}>
              Show in graph
            </a>
          )}
        </div>
      </div>

      {literal && (
        <p className="small note">
          This is a literal value, not a thing: the extractor returned it as the object of an attribute such as{" "}
          <span className="rel-name">jobTitle</span>. Newer builds fold these into the owning entity&rsquo;s attributes.
        </p>
      )}

      {(aliases.length > 0 || Object.keys(attrs).length > 0) && (
        <section className="detail-sec">
          {aliases.length > 0 && (
            <div className="detail-row">
              <h3 className="label">Aliases merged</h3>
              <div className="chip-row">
                {aliases.map((a) => (
                  <span key={a} className="alias-chip">
                    {a}
                  </span>
                ))}
              </div>
            </div>
          )}
          {Object.entries(attrs).map(([k, values]) => (
            <div className="detail-row" key={k}>
              <h3 className="label">{k}</h3>
              <div className="chip-row">
                {values.map((v) => (
                  <span key={v} className="attr-chip">
                    {v}
                  </span>
                ))}
              </div>
            </div>
          ))}
          {attrEdges.length > 0 && (
            <div className="detail-row">
              <h3 className="label">Attribute evidence</h3>
              {attrEdges.map((x) => (
                <div key={x.target} className="attr-evidence">
                  <span className="small">
                    <span className="rel-name">{predicateLabel(x.predicate)}</span> = {g.byId.get(x.target)?.name ?? x.target}
                  </span>
                  <EvidenceChips keys={x.evidence ?? []} terms={[e.name, ...(e.aliases ?? []), g.byId.get(x.target)?.name ?? ""]} total={x.count} compact />
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="detail-sec">
        <h3 className="label">Calls mentioning it</h3>
        <Timeline present={e.transcripts ?? []} />
      </section>

      {!literal && (
        <section className="detail-sec">
          <h3 className="label">Neighbourhood</h3>
          <EgoGraph e={e} g={g} />
        </section>
      )}

      <section className="detail-sec">
        <h3 className="label">
          Outgoing <Badge>{fmtInt(out.filter((x) => !isAttributePredicate(x.predicate)).length)}</Badge>
        </h3>
        <RelationGroups e={e} g={g} edges={out} direction="out" />
      </section>
      <section className="detail-sec">
        <h3 className="label">
          Incoming <Badge>{fmtInt(inc.filter((x) => !isAttributePredicate(x.predicate)).length)}</Badge>
        </h3>
        <RelationGroups e={e} g={g} edges={inc} direction="in" />
      </section>
    </div>
  );
}
