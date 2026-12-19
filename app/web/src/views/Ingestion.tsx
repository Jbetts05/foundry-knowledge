import { Fragment, useState, type ReactNode } from "react";
import { useArtifact, useManifest, type Loadable } from "../lib/api";
import { fmtInt, odataShort } from "../lib/format";
import { JsonView } from "../components/JsonView";
import { Badge, EmptyState, Loading, PageHead, Panel, Tabs } from "../components/ui";

type Json = Record<string, unknown>;

const RESOURCES = [
  { id: "knowledge_source", label: "Knowledge source" },
  { id: "datasource", label: "Datasource" },
  { id: "skillset", label: "Skillset" },
  { id: "indexer", label: "Indexer" },
  { id: "index", label: "Chunk index" },
  { id: "graphIndex", label: "Graph index" },
] as const;

type ResourceId = (typeof RESOURCES)[number]["id"] | "status" | "indexer_status";

const SKILL_PLUMBING = new Set(["@odata.type", "name", "description", "context", "inputs", "outputs", "ontology", "resourceUri", "apiKey", "authIdentity", "azureOpenAITokenizerParameters"]);
const HIDDEN_SUBKEYS = new Set(["endpoint", "resourceUri", "apiKey", "authIdentity"]);

function get(obj: unknown, ...path: string[]): unknown {
  let cur: unknown = obj;
  for (const p of path) {
    if (!cur || typeof cur !== "object") return undefined;
    cur = (cur as Json)[p];
  }
  return cur;
}

const str = (v: unknown) => (v === null || v === undefined ? undefined : String(v));

function compact(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value !== "object") return String(value);
  if (Array.isArray(value)) return value.length ? value.map(compact).join(", ") : "[]";
  const parts = Object.entries(value as Json)
    .filter(([k, v]) => v !== null && v !== undefined && !HIDDEN_SUBKEYS.has(k) && typeof v !== "object")
    .map(([k, v]) => `${k}: ${v}`);
  return parts.length ? parts.join(" · ") : "{…}";
}

function MapNode({ kind, name, detail, onClick, active }: { kind: string; name?: string; detail?: ReactNode; onClick?: () => void; active?: boolean }) {
  return (
    <button type="button" className={active ? "map-node active" : "map-node"} onClick={onClick} disabled={!onClick}>
      <span className="map-kind">{kind}</span>
      <span className="map-name num">{name ?? "—"}</span>
      {detail && <span className="map-detail">{detail}</span>}
    </button>
  );
}

function StatusFacts({ data }: { data: Json }) {
  const last = (get(data, "lastResult") ?? get(data, "status", "lastResult")) as Json | undefined;
  const facts: [string, unknown][] = [
    ["status", data.status],
    ["last run", last?.status],
    ["items processed", last?.itemsProcessed ?? last?.itemCount],
    ["items failed", last?.itemsFailed ?? last?.failedItemCount],
    ["started", last?.startTime],
    ["ended", last?.endTime],
  ];
  const shown = facts.filter(([, v]) => v !== undefined && v !== null && typeof v !== "object");
  if (!shown.length) return null;
  return (
    <dl className="kv">
      {shown.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd className="num">{String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function FieldsTable({ index }: { index: Json }) {
  const fields = (index.fields as Json[] | undefined) ?? [];
  if (!fields.length) return null;
  const flags = ["key", "searchable", "filterable", "sortable", "facetable", "retrievable"];
  return (
    <div className="table-scroll">
      <table className="table compact">
        <thead>
          <tr>
            <th>Field</th>
            <th>Type</th>
            {flags.map((f) => (
              <th key={f} className="center">
                {f}
              </th>
            ))}
            <th>Notes</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((f) => (
            <tr key={String(f.name)}>
              <td className="mono-label">{String(f.name)}</td>
              <td className="num muted">{String(f.type)}</td>
              {flags.map((k) => (
                <td key={k} className="center">
                  {f[k] ? <span className="tick" aria-label="yes">●</span> : <span className="dim" aria-label="no">·</span>}
                </td>
              ))}
              <td className="small muted">
                {[f.dimensions ? `${f.dimensions} dims` : null, f.analyzer ? `analyzer ${f.analyzer}` : null, f.vectorSearchProfile ? String(f.vectorSearchProfile) : null]
                  .filter(Boolean)
                  .join(" · ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Ingestion() {
  const manifest = useManifest();
  const has = (p: string) => manifest?.artifacts.includes(p) ?? false;
  const loads: Record<string, Loadable<Json>> = {
    knowledge_source: useArtifact<Json>("pipeline/knowledge_source.json"),
    datasource: useArtifact<Json>("pipeline/datasource.json"),
    skillset: useArtifact<Json>("pipeline/skillset.json"),
    indexer: useArtifact<Json>("pipeline/indexer.json"),
    index: useArtifact<Json>("pipeline/index.json"),
    graphIndex: useArtifact<Json>("pipeline/graphIndex.json"),
    status: useArtifact<Json>(has("pipeline/status.json") ? "pipeline/status.json" : null),
    indexer_status: useArtifact<Json>(has("pipeline/indexer_status.json") ? "pipeline/indexer_status.json" : null),
  };
  const [tab, setTab] = useState<ResourceId>("skillset");
  const data = (id: string) => (loads[id]?.status === "ok" ? (loads[id] as { data: Json }).data : null);

  const lede = (
    <>
      You create one resource: a <em>knowledge source</em> that points at a Blob container and switches on graph extraction.
      Azure AI Search then generates the classic indexing pipeline for you: a datasource that reads the container, a
      skillset that chunks, embeds and extracts triples, an indexer that runs it, an index for the chunks and a graph
      index for the triples. These are the definitions it generated, captured by step 05.
    </>
  );

  const core = RESOURCES.map((r) => loads[r.id]);
  if (manifest && core.every((l) => l.status === "missing")) {
    return (
      <>
        <PageHead title="Ingestion" lede={lede} />
        <EmptyState title="No pipeline definitions have been captured yet." script="05_entity_graph" />
      </>
    );
  }
  if (core.some((l) => l.status === "loading") && !core.some((l) => l.status === "ok")) {
    return (
      <>
        <PageHead title="Ingestion" lede={lede} />
        <Loading />
      </>
    );
  }

  const ks = data("knowledge_source");
  const ds = data("datasource");
  const sk = data("skillset");
  const ix = data("indexer");
  const idx = data("index");
  const gi = data("graphIndex");
  const status = data("status");
  const ixStatus = data("indexer_status");
  const skills = ((sk?.skills as Json[] | undefined) ?? []).filter(Boolean);
  const selectors = (get(sk, "indexProjections", "selectors") as Json[] | undefined) ?? [];
  const blob = get(ks, "azureBlobParameters") as Json | undefined;

  const tabs: { id: ResourceId; label: string; disabled?: boolean }[] = [
    ...RESOURCES.map((r) => ({ id: r.id as ResourceId, label: r.label, disabled: loads[r.id].status !== "ok" })),
    ...(status ? [{ id: "status" as ResourceId, label: "Status" }] : []),
    ...(ixStatus ? [{ id: "indexer_status" as ResourceId, label: "Indexer status" }] : []),
  ];
  const current = data(tab);

  return (
    <>
      <PageHead title="Ingestion" lede={lede} />

      <Panel title="Generated resources" meta="select a resource to inspect its definition">
        <div className="resource-map">
          <div className="map-row map-top">
            <MapNode
              kind="Knowledge source"
              name={str(ks?.name)}
              detail={blob ? `kind ${str(ks?.kind)} · graph “${str(get(blob, "graphExtraction", "graphName"))}”` : undefined}
              onClick={ks ? () => setTab("knowledge_source") : undefined}
              active={tab === "knowledge_source"}
            />
            <span className="map-creates">generates ↓</span>
          </div>
          <div className="map-row map-flow">
            <MapNode kind="Blob container" name={str(get(ds, "container", "name") ?? blob?.containerName)} detail="earnings-call .txt files" />
            <span className="map-arrow" aria-hidden />
            <MapNode kind="Datasource" name={str(ds?.name)} detail={ds ? `type ${str(ds.type)}` : undefined} onClick={ds ? () => setTab("datasource") : undefined} active={tab === "datasource"} />
            <span className="map-arrow" aria-hidden />
            <MapNode
              kind="Indexer"
              name={str(ix?.name)}
              detail={ix ? `schedule ${str(get(ix, "schedule", "interval")) ?? "manual"}` : undefined}
              onClick={ix ? () => setTab("indexer") : undefined}
              active={tab === "indexer"}
            />
            <span className="map-arrow" aria-hidden />
            <MapNode
              kind="Skillset"
              name={str(sk?.name)}
              detail={skills.length ? skills.map((s) => odataShort(String(s["@odata.type"]))).join(" → ") : undefined}
              onClick={sk ? () => setTab("skillset") : undefined}
              active={tab === "skillset"}
            />
            <span className="map-arrow" aria-hidden />
            <div className="map-split">
              <MapNode kind="Chunk index" name={str(idx?.name)} detail="text + vectors per chunk" onClick={idx ? () => setTab("index") : undefined} active={tab === "index"} />
              <MapNode
                kind="Graph index"
                name={str(gi?.name)}
                detail={gi ? `${str(get(gi, "graphProfile", "kind")) ?? "graph"} · provenance → chunk index` : undefined}
                onClick={gi ? () => setTab("graphIndex") : undefined}
                active={tab === "graphIndex"}
              />
            </div>
          </div>
        </div>
        {(status || ixStatus) && (
          <div className="map-status">
            {status && <StatusFacts data={status} />}
            {ixStatus && <StatusFacts data={ixStatus} />}
          </div>
        )}
      </Panel>

      <div className="grid-2-1">
        <Panel title="Skill chain" meta={sk ? <span className="num">{str(sk.name)}</span> : undefined}>
          {skills.length ? (
            <ol className="skills">
              {skills.map((s, i) => {
                const settings = Object.entries(s).filter(([k, v]) => !SKILL_PLUMBING.has(k) && v !== null && v !== undefined && !(Array.isArray(v) && !v.length));
                const ontologyChars = typeof get(s, "ontology", "inlineJsonLd") === "string" ? (get(s, "ontology", "inlineJsonLd") as string).length : null;
                return (
                  <li key={i} className="skill">
                    <div className="skill-index num">{i + 1}</div>
                    <div className="skill-body">
                      <div className="skill-head">
                        <h3>{odataShort(String(s["@odata.type"]))}</h3>
                        <span className="num muted small">{String(s["@odata.type"] ?? "")}</span>
                      </div>
                      {typeof s.description === "string" && <p className="skill-desc">{s.description}</p>}
                      <div className="skill-io">
                        <span className="io-label">runs per</span>
                        <code className="inline-code">{String(s.context ?? "/document")}</code>
                      </div>
                      <div className="skill-io">
                        <span className="io-label">reads</span>
                        {((s.inputs as Json[]) ?? []).map((inp) => (
                          <code key={String(inp.name)} className="inline-code">
                            {String(inp.name)} ← {String(inp.source ?? "")}
                          </code>
                        ))}
                      </div>
                      <div className="skill-io">
                        <span className="io-label">writes</span>
                        {((s.outputs as Json[]) ?? []).map((out) => (
                          <code key={String(out.name)} className="inline-code">
                            {String(out.name)} → {String(out.targetName ?? out.name)}
                          </code>
                        ))}
                      </div>
                      {(settings.length > 0 || ontologyChars) && (
                        <dl className="kv skill-settings">
                          {settings.map(([k, v]) => (
                            <div key={k}>
                              <dt>{k}</dt>
                              <dd className="num">{compact(v)}</dd>
                            </div>
                          ))}
                          {ontologyChars && (
                            <div>
                              <dt>ontology</dt>
                              <dd className="num">inline JSON-LD, {fmtInt(ontologyChars)} chars</dd>
                            </div>
                          )}
                        </dl>
                      )}
                    </div>
                  </li>
                );
              })}
            </ol>
          ) : (
            <p className="muted">The skillset definition is not available.</p>
          )}
        </Panel>

        <div className="stack">
          <Panel title="Index projections" meta="where each enrichment lands">
            {selectors.length ? (
              <ul className="projections">
                {selectors.map((sel, i) => {
                  const ctx = String(sel.sourceContext ?? "");
                  // Mapping sources repeat the long source context; show only the part after it.
                  const short = (s: string) => (ctx && s.startsWith(`${ctx}/`) ? `…/${s.slice(ctx.length + 1)}` : s);
                  return (
                    <li key={i}>
                      <div className="proj-head">
                        <span className="num">{String(sel.targetIndexName)}</span>
                        <span className="muted small">
                          one document per <code className="inline-code">{ctx}</code>
                        </span>
                      </div>
                      <dl className="proj-maps">
                        {((sel.mappings as Json[]) ?? []).map((m) => (
                          <Fragment key={String(m.name)}>
                            <dt className="mono-label">{String(m.name)}</dt>
                            <dd className="muted num small" aria-hidden="true">
                              ←
                            </dd>
                            <dd className="muted num small" title={String(m.source ?? "")}>
                              {short(String(m.source ?? ""))}
                            </dd>
                          </Fragment>
                        ))}
                      </dl>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="muted small">No index projections in this skillset.</p>
            )}
          </Panel>
          <Panel title="Why two indexes">
            <p className="small">
              The <strong>chunk index</strong> holds each passage with its embedding, for hybrid (keyword + vector) search.
              The <strong>graph index</strong> stores one row per extracted triple (subject, predicate, object, types,
              confidence) and points back to the chunk it came from. Graph queries walk the triples; provenance turns each
              answer back into readable evidence.
            </p>
            {gi && <Badge tone="teal">{`graphProfile.kind = ${str(get(gi, "graphProfile", "kind"))}`}</Badge>}
          </Panel>
        </div>
      </div>

      <Panel title="Definitions" flush>
        <div className="tabs-bar">
          <Tabs tabs={tabs} value={tab} onChange={setTab} label="Generated resource definitions" />
        </div>
        <div className="tab-body">
          {current ? (
            <>
              {(tab === "index" || tab === "graphIndex") && <FieldsTable index={current} />}
              <JsonView data={current} openDepth={1} maxHeight={560} />
            </>
          ) : (
            <p className="muted">This resource definition was not captured.</p>
          )}
        </div>
      </Panel>
    </>
  );
}
