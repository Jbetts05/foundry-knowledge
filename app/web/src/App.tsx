import { useEffect, type ReactNode } from "react";
import { ManifestContext, useResource, type Loadable } from "./lib/api";
import { href, useRoute } from "./lib/router";
import { fmtInt } from "./lib/format";
import type { Manifest } from "./types";
import { Overview } from "./views/Overview";
import { Ontology } from "./views/Ontology";
import { Ingestion } from "./views/Ingestion";
import { Entities } from "./views/Entities";
import { GraphView } from "./views/GraphView";
import { Queries } from "./views/Queries";
import { Topics } from "./views/Topics";
import { Compare } from "./views/Compare";
import { Logs } from "./views/Logs";

interface NavItem {
  id: string;
  label: string;
  script?: string;
  /** Artifacts that make this view meaningful; the nav dims the item when none exist. */
  needs?: string[];
}

const NAV: { group: string; items: NavItem[] }[] = [
  { group: "Start", items: [{ id: "overview", label: "Overview" }] },
  {
    group: "Build",
    items: [
      { id: "ontology", label: "Ontology", script: "04", needs: ["ontology.json"] },
      { id: "ingestion", label: "Ingestion", script: "05", needs: ["pipeline/skillset.json"] },
    ],
  },
  {
    group: "Explore",
    items: [
      { id: "entities", label: "Entities", script: "06", needs: ["graph/entities.json"] },
      { id: "graph", label: "Graph", script: "06", needs: ["graph/edges.json"] },
      { id: "queries", label: "Queries", script: "06", needs: ["graph/gql.json"] },
      { id: "topics", label: "Topics", script: "07", needs: ["topics/tree.json", "topics/sitemap.json"] },
    ],
  },
  {
    group: "Evaluate",
    items: [
      { id: "compare", label: "Compare", script: "08", needs: ["eval/results.json"] },
      { id: "logs", label: "Run logs" },
    ],
  },
];

const VIEWS: Record<string, (props: { parts: string[]; query: URLSearchParams }) => ReactNode> = {
  overview: () => <Overview />,
  ontology: () => <Ontology />,
  ingestion: () => <Ingestion />,
  entities: ({ parts, query }) => <Entities selected={parts[0] ?? null} query={query} />,
  graph: ({ query }) => <GraphView query={query} />,
  queries: ({ parts }) => <Queries selected={parts[0] ?? null} />,
  topics: ({ parts }) => <Topics selected={parts[0] ?? null} />,
  compare: ({ parts }) => <Compare selected={parts[0] ?? null} />,
  logs: ({ parts }) => <Logs selected={parts[0] ?? null} />,
};

function Brand() {
  return (
    <a className="brand" href={href("overview")}>
      <svg viewBox="0 0 32 32" className="brand-mark" aria-hidden>
        <rect width="32" height="32" rx="7" fill="#B11F4B" />
        <path d="M10 21.5L16 10.5l6.5 9.5M10 21.5h12.5" stroke="#FBEFF2" strokeWidth="1.6" fill="none" strokeLinecap="round" />
        <circle cx="10" cy="21.5" r="2.6" fill="#FFFFFF" />
        <circle cx="16" cy="10.5" r="2.6" fill="#FFFFFF" />
        <circle cx="22.5" cy="20" r="2.9" fill="#E9B44C" />
      </svg>
      <span>
        <strong>Graph Lab</strong>
        <small>Foundry IQ explorer</small>
      </span>
    </a>
  );
}

function Sidebar({ current, manifest }: { current: string; manifest: Loadable<Manifest> }) {
  const m = manifest.status === "ok" ? manifest.data : null;
  const has = (item: NavItem) => !item.needs || !m || item.needs.some((n) => m.artifacts.includes(n));
  return (
    <aside className="sidebar">
      <Brand />
      <nav aria-label="Views">
        {NAV.map((g) => (
          <div className="nav-group" key={g.group}>
            <span className="nav-label">{g.group}</span>
            {g.items.map((item) => {
              const ready = has(item);
              return (
                <a
                  key={item.id}
                  href={href(item.id)}
                  className={["nav-item", current === item.id ? "active" : "", ready ? "" : "pending"].join(" ")}
                  aria-current={current === item.id ? "page" : undefined}
                  title={
                    item.script
                      ? ready
                        ? `Built by scripts/${item.script}_*.py`
                        : `Not generated yet: run scripts/${item.script}_*.py`
                      : undefined
                  }
                >
                  <span>{item.label}</span>
                  {item.script && <span className="nav-step num">{item.script}</span>}
                </a>
              );
            })}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        {m ? (
          <>
            <div className="side-row">
              <span>Transcripts exported</span>
              <span className="num">{fmtInt(m.corpus.transcripts.length)}</span>
            </div>
            <div className="side-row">
              <span>Chunks exported</span>
              <span className="num">{fmtInt(m.corpus.chunks)}</span>
            </div>
            <div className="side-row">
              <span>Live queries</span>
              <span className={m.live ? "live-on" : "live-off"}>{m.live ? "on" : "off"}</span>
            </div>
          </>
        ) : manifest.status === "error" ? (
          <span className="side-error">API unreachable</span>
        ) : null}
      </div>
    </aside>
  );
}

function Footer() {
  return (
    <footer className="footer">
      <p>
        Corpus: Microsoft earnings-call transcripts from the Foundry IQ skills sample data, used under the{" "}
        <a href="/api/license" target="_blank" rel="noreferrer">
          Community Data License Agreement – Permissive 2.0
        </a>
        .
      </p>
      <p>A learning lab, not production software. Extracted facts can be wrong; always read the evidence.</p>
    </footer>
  );
}

export function App() {
  const route = useRoute();
  const manifest = useResource<Manifest>("/api/manifest");
  const view = VIEWS[route.view] ? route.view : "overview";

  useEffect(() => {
    document.querySelector(".main")?.scrollTo({ top: 0 });
  }, [route.view]);

  useEffect(() => {
    const item = NAV.flatMap((g) => g.items).find((i) => i.id === view);
    document.title = `${item && view !== "overview" ? `${item.label} · ` : ""}Foundry IQ Graph Lab`;
  }, [view]);

  return (
    <ManifestContext.Provider value={manifest}>
      <div className="shell">
        <Sidebar current={view} manifest={manifest} />
        <main className="main" id="main">
          {manifest.status === "error" && (
            <div className="banner" role="alert">
              The explorer API did not answer ({manifest.error}). Start it with{" "}
              <code className="inline-code">python -m uvicorn app.api.main:app</code>.
            </div>
          )}
          <div className="view" key={view}>
            {VIEWS[view]({ parts: route.parts, query: route.query })}
          </div>
          <Footer />
        </main>
      </div>
    </ManifestContext.Provider>
  );
}
