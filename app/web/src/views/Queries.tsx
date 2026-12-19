import { useMemo, useState } from "react";
import { postJson, useArtifact, useManifest } from "../lib/api";
import { chunkKeyFromId, fmtInt, fmtMs } from "../lib/format";
import { href } from "../lib/router";
import { useGraph } from "../lib/useGraph";
import type { GqlDiagnostic, GqlExample } from "../types";
import { CodeBlock } from "../components/Code";
import { EvidenceChips } from "../components/Evidence";
import { JsonView } from "../components/JsonView";
import { Badge, CopyButton, ErrorNote, Load, PageHead, Panel } from "../components/ui";
import type { GraphModel } from "../lib/graph";

type Lookup = (value: string) => string | null;

function useEntityLookup(): Lookup {
  const graph = useGraph();
  return useMemo(() => {
    if (graph.status !== "ok") return () => null;
    const g: GraphModel = graph.data;
    const index = new Map<string, string>();
    for (const e of g.entities) {
      for (const n of [e.name, ...(e.aliases ?? [])]) {
        const k = n.toLowerCase();
        const prev = index.get(k);
        if (!prev || (g.byId.get(prev)?.degree ?? 0) < e.degree) index.set(k, e.id);
      }
    }
    return (v: string) => index.get(v.toLowerCase()) ?? null;
  }, [graph]);
}

function columnsOf(rows: Record<string, unknown>[]): string[] {
  const cols: string[] = [];
  for (const r of rows) for (const k of Object.keys(r)) if (!k.startsWith("@") && !cols.includes(k)) cols.push(k);
  return cols;
}

function Cell({ value, lookup }: { value: unknown; lookup: Lookup }) {
  if (value === null || value === undefined) return <span className="dim">—</span>;
  if (typeof value === "number") return <span className="num">{value.toLocaleString("en-US")}</span>;
  if (typeof value === "string") {
    const id = lookup(value);
    return id ? <a href={href("entities", id)}>{value}</a> : <>{value}</>;
  }
  if (Array.isArray(value) && value.every((v) => typeof v !== "object")) return <>{value.join(", ")}</>;
  return <code className="inline-code">{JSON.stringify(value)}</code>;
}

function ResultsTable({
  rows,
  lookup,
  evidenceOf,
}: {
  rows: Record<string, unknown>[];
  lookup: Lookup;
  evidenceOf?: (i: number) => { keys: string[]; total?: number | null; terms: string[] };
}) {
  const cols = columnsOf(rows);
  if (!rows.length) return <p className="muted small pad">The query ran and matched no rows.</p>;
  return (
    <div className="table-scroll">
      <table className="table compact results">
        <thead>
          <tr>
            <th className="right">#</th>
            {cols.map((c) => (
              <th key={c}>{c}</th>
            ))}
            {evidenceOf && <th>Evidence</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const ev = evidenceOf?.(i);
            return (
              <tr key={i}>
                <td className="num right muted">{i + 1}</td>
                {cols.map((c) => (
                  <td key={c}>
                    <Cell value={r[c]} lookup={lookup} />
                  </td>
                ))}
                {ev && (
                  <td className="evidence-cell">
                    <EvidenceChips keys={ev.keys} total={ev.total} terms={ev.terms} compact />
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function stringsIn(row: Record<string, unknown>): string[] {
  return Object.values(row).flatMap((v) => (typeof v === "string" ? [v] : Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []));
}

function Statistics({ stats }: { stats?: Record<string, unknown> }) {
  if (!stats) return null;
  const entries = Object.entries(stats).filter(([, v]) => v !== null && typeof v !== "object");
  if (!entries.length) return null;
  return (
    <dl className="stat-strip">
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd className="num">{typeof v === "number" && /ms$/i.test(k) ? fmtMs(v) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Diagnostics({ list }: { list?: GqlDiagnostic[] }) {
  if (!list?.length) return null;
  return (
    <ul className="diagnostics">
      {list.map((d, i) => (
        <li key={i}>
          <Badge tone={/error/i.test(d.severity ?? "") ? "danger" : "ochre"}>{d.severity ?? "note"}</Badge>
          <span className="num small">{d.code}</span>
          <span className="small">{d.message}</span>
        </li>
      ))}
    </ul>
  );
}

export function Queries({ selected }: { selected: string | null }) {
  const examples = useArtifact<GqlExample[]>("graph/gql.json");
  const manifest = useManifest();
  return (
    <>
      <PageHead
        title="Queries"
        lede={
          <>
            GQL is the graph query language the graph index speaks: you draw the pattern you want with{" "}
            <code className="inline-code">(node)-[:relationship]-&gt;(node)</code> and the index returns every match. Each
            match carries provenance, the chunks the triples were extracted from, so an answer can always be traced back to
            the transcript.
          </>
        }
      />
      <Load value={examples} what="The saved GQL examples (graph/gql.json)" script="06_explore_graph">
        {(list) => <QueriesBody list={Array.isArray(list) ? list : []} selected={selected} />}
      </Load>
      {manifest?.live && <LiveConsole />}
    </>
  );
}

function QueriesBody({ list, selected }: { list: GqlExample[]; selected: string | null }) {
  const lookup = useEntityLookup();
  const index = Math.min(Math.max(0, Number(selected ?? 1) - 1 || 0), Math.max(0, list.length - 1));
  const ex = list[index];
  if (!ex) return <p className="muted">The examples file is empty.</p>;
  const rows = ex.rows ?? [];
  return (
    <div className="split split-narrow">
      <nav className="example-list" aria-label="Saved queries">
        <ol>
          {list.map((e, i) => (
            <li key={i}>
              <a href={href("queries", i + 1)} className={i === index ? "active" : ""} aria-current={i === index ? "page" : undefined}>
                <span className="num example-n">{String(i + 1).padStart(2, "0")}</span>
                <span className="example-title">{e.title}</span>
                <span className="num muted small">{e.error ? "error" : fmtInt(e.rows?.length ?? 0)}</span>
              </a>
            </li>
          ))}
        </ol>
      </nav>
      <div className="stack">
        <Panel title={ex.title} actions={<CopyButton text={ex.gql} label="Copy GQL" />}>
          {ex.lesson && <p className="lesson">{ex.lesson}</p>}
          <CodeBlock code={ex.gql.trim()} lang="gql" className="gql" />
          <Statistics stats={ex.statistics} />
          <Diagnostics list={ex.diagnostics} />
          {ex.error && <ErrorNote>{ex.error}</ErrorNote>}
        </Panel>
        {!ex.error && (
          <Panel title="Results" meta={`${fmtInt(rows.length)} ${rows.length === 1 ? "row" : "rows"}`} flush>
            <ResultsTable
              rows={rows.map((r) => r.row ?? {})}
              lookup={lookup}
              evidenceOf={(i) => ({ keys: rows[i].evidence ?? [], total: rows[i].evidenceCount, terms: stringsIn(rows[i].row ?? {}) })}
            />
          </Panel>
        )}
      </div>
    </div>
  );
}

const STARTER = "MATCH (p:Person)-[r:`worksFor`]->(o:Organization)\nRETURN p.name AS person, o.name AS organization\nLIMIT 20";

interface LiveRow {
  [key: string]: unknown;
  "@search.graphProvenance"?: { evidence?: { chunkId?: string }[]; evidenceCount?: { value?: number } };
}

function provenance(row: LiveRow): { keys: string[]; total: number | null } {
  const p = row["@search.graphProvenance"];
  const keys = (p?.evidence ?? []).map((x) => (x?.chunkId ? chunkKeyFromId(x.chunkId) : "")).filter(Boolean);
  return { keys: [...new Set(keys)], total: p?.evidenceCount?.value ?? null };
}

function LiveConsole() {
  const [gql, setGql] = useState(STARTER);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: true; data: Record<string, unknown>; ms: number } | { ok: false; error: string; status: number } | null>(null);
  const lookup = useEntityLookup();

  const run = async () => {
    setBusy(true);
    const t0 = performance.now();
    const res = await postJson<Record<string, unknown>>("/api/live/gql", { gql });
    setResult(res.ok ? { ok: true, data: res.data, ms: performance.now() - t0 } : { ok: false, error: res.error, status: res.status });
    setBusy(false);
  };

  const rows = result?.ok && Array.isArray(result.data.value) ? (result.data.value as LiveRow[]) : [];
  const stats = result?.ok ? (result.data["@search.graphStats"] as Record<string, unknown> | undefined) : undefined;
  const diags = result?.ok ? (result.data["@search.graphDiagnostics"] as GqlDiagnostic[] | undefined) : undefined;

  return (
    <Panel title="Run your own query" meta="live · read-only queries against the graph index" className="live-panel">
      <p className="small muted">
        Write queries are refused by the API. Relationship names are case-sensitive and written in backticks, as in the
        examples above. Results come back with provenance, shown as evidence chips.
      </p>
      <textarea
        className="gql-input"
        value={gql}
        onChange={(e) => setGql(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void run();
        }}
        spellCheck={false}
        rows={6}
        aria-label="GQL query"
      />
      <div className="toolbar">
        <button type="button" className="btn btn-primary" onClick={run} disabled={busy || !gql.trim()}>
          {busy ? "Running…" : "Run query"}
        </button>
        <span className="small muted">Ctrl + Enter</span>
        {result?.ok && <span className="small muted num">{fmtMs(result.ms)} round trip</span>}
      </div>
      {result && !result.ok && (
        <ErrorNote>
          {result.status ? `HTTP ${result.status}: ` : ""}
          {result.error}
        </ErrorNote>
      )}
      {result?.ok && (
        <div className="stack">
          <Statistics stats={stats} />
          <Diagnostics list={diags} />
          <ResultsTable
            rows={rows}
            lookup={lookup}
            evidenceOf={(i) => {
              const p = provenance(rows[i]);
              return { keys: p.keys.slice(0, 6), total: p.total ?? p.keys.length, terms: stringsIn(rows[i]) };
            }}
          />
          <details className="disclosure">
            <summary>Raw response</summary>
            <JsonView data={result.data} openDepth={1} />
          </details>
        </div>
      )}
    </Panel>
  );
}
