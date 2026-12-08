import { useMemo, type ReactNode } from "react";
import { useArtifact, useManifest } from "../lib/api";
import { useCorpus } from "../lib/corpus";
import { normalizeEval } from "../lib/evaluation";
import { fmtDate, fmtInt, fmtPct, fmtShortDate, predicateLabel, typeColor, typeLabel, isLiteralType, sortTranscripts } from "../lib/format";
import { entityHref, href } from "../lib/router";
import { buildTopics } from "../lib/topics";
import { useGraph, useSummary } from "../lib/useGraph";
import { predicateCoverage } from "../lib/graph";
import type { OntologyArtifact, TopicTree } from "../types";
import { Badge, Bar, PageHead, Panel, TypeDot } from "../components/ui";

interface Stage {
  step: string;
  title: string;
  what: string;
  view: string;
  ready: boolean | null;
  figures: [string, ReactNode][];
  extra?: ReactNode;
}

function StageCell({ stage, index }: { stage: Stage; index: number }) {
  return (
    <a className={stage.ready === false ? "stage pending" : "stage"} href={href(stage.view)}>
      <div className="stage-top">
        <span className="stage-index num">{String(index + 1).padStart(2, "0")}</span>
        <span className="stage-step num" title="Script that produces this stage">
          scripts/{stage.step}
        </span>
      </div>
      <h3>{stage.title}</h3>
      <p className="stage-what">{stage.what}</p>
      <dl className="stage-figures">
        {stage.figures.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className="num">{v}</dd>
          </div>
        ))}
      </dl>
      {stage.extra}
      <span className="stage-link">{stage.ready === false ? "Not generated yet" : "Open"}</span>
    </a>
  );
}

export function Overview() {
  const manifest = useManifest();
  const corpus = useCorpus();
  const summary = useSummary();
  const graph = useGraph();
  const ontology = useArtifact<OntologyArtifact>("ontology.json");
  const has = (p: string) => (manifest ? manifest.artifacts.includes(p) : null);
  const tree = useArtifact<TopicTree>(has("topics/tree.json") ? "topics/tree.json" : null);
  const sitemap = useArtifact<{ nodes?: unknown[] }>(has("topics/tree.json") === false && has("topics/sitemap.json") ? "topics/sitemap.json" : null);
  const evalRes = useArtifact<unknown>(has("eval/results.json") ? "eval/results.json" : null);

  const s = summary.status === "ok" ? summary.data : null;
  const o = ontology.status === "ok" ? ontology.data.summary : null;
  const topicModel = useMemo(
    () => buildTopics(tree.status === "ok" ? tree.data : null, sitemap.status === "ok" ? sitemap.data : null, null),
    [tree, sitemap],
  );
  const topicCount = topicModel?.topics.length;
  const topicLevels = topicModel?.levels;
  const ev = useMemo(() => (evalRes.status === "ok" ? normalizeEval(evalRes.data) : null), [evalRes]);
  const cov = predicateCoverage(s, ontology.status === "ok" ? ontology.data : null);

  const stages: Stage[] = [
    {
      step: "02–03",
      title: "Corpus",
      what: "Earnings-call transcripts are downloaded, checksummed and uploaded to Blob storage.",
      view: "logs",
      ready: manifest ? manifest.logs.includes("02_fetch_corpus") : null,
      figures: [
        ["transcripts", fmtInt(corpus.total)],
        ["in the graph build", fmtInt(corpus.processed.length)],
        ["chunks exported", fmtInt(manifest?.corpus.chunks)],
      ],
    },
    {
      step: "04",
      title: "Ontology",
      what: "A small OWL vocabulary tells extraction which entity types and relations matter.",
      view: "ontology",
      ready: has("ontology.json"),
      figures: [
        ["classes", fmtInt(o?.classes?.length)],
        ["relationships", fmtInt(o?.relationships?.length)],
        ["attributes", fmtInt(o?.attributes?.length)],
      ],
    },
    {
      step: "05–06",
      title: "Entity graph",
      what: "Azure AI Search extracts triples per chunk, resolves entities and keeps provenance.",
      view: "entities",
      ready: has("graph/entities.json"),
      figures: [
        ["entities", fmtInt(s?.entities)],
        ["relationships", fmtInt(s?.relationships)],
        ["triples", fmtInt(s?.triples)],
      ],
    },
    {
      step: "07",
      title: "Topic graph",
      what: "The same chunks are clustered bottom-up into a labelled hierarchy of topics.",
      view: "topics",
      ready: manifest ? has("topics/tree.json") || has("topics/sitemap.json") : null,
      figures: [
        ["topics", fmtInt(topicCount)],
        ["levels", fmtInt(topicLevels)],
      ],
    },
    {
      step: "08",
      title: "Retrieval comparison",
      what: "Questions are answered with and without the graphs, then scored for recall and grounding.",
      view: "compare",
      ready: has("eval/results.json"),
      figures: [
        ["questions", fmtInt(ev?.questions.length)],
        ["arms", fmtInt(ev?.arms.length)],
      ],
      extra: ev?.arms.length ? (
        <div className="stage-arms">
          {ev.arms.map((a) => (
            <div key={a.id} className="stage-arm" title={`${a.label}: mean recall`}>
              <span>{a.label}</span>
              <Bar value={ev.aggregate[a.id]?.recall ?? 0} />
              <span className="num">{fmtPct(ev.aggregate[a.id]?.recall)}</span>
            </div>
          ))}
        </div>
      ) : undefined,
    },
  ];

  const byType = Object.entries(s?.byType ?? {}).sort((a, b) => b[1] - a[1]);
  const typeMax = Math.max(1, ...byType.map(([, n]) => n));
  const byPred = [...cov.extracted.entries()].sort((a, b) => b[1].triples - a[1].triples);
  const predMax = Math.max(1, ...byPred.map(([, v]) => v.triples));
  const perT = s?.perTranscript ?? {};
  const perTMax = Math.max(1, ...Object.values(perT));
  const coverage = sortTranscripts([...corpus.all, ...Object.keys(perT)]);

  const top =
    graph.status === "ok"
      ? [...graph.data.entities].filter((e) => !isLiteralType(e.type)).sort((a, b) => b.degree - a.degree).slice(0, 8)
      : [];
  const runs = manifest ? Object.values(manifest.runs) : [];
  const unused = cov.unused;

  return (
    <>
      <PageHead
        title="Foundry IQ graph lab"
        lede={
          <>
            Microsoft&rsquo;s quarterly earnings calls ({corpus.total ? fmtInt(corpus.total) : "a few dozen"} transcripts) go
            into Azure AI Search. A managed knowledge source splits them into
            chunks and, guided by a four-class ontology, extracts an <em>entity graph</em> of people, companies and
            products with every fact linked to the passage it came from. The same chunks are also clustered into a{" "}
            <em>topic graph</em>. Finally the lab asks questions with and without those graphs to see whether they help.
            Each view here is one of those steps, built from the JSON the scripts saved.
          </>
        }
      />

      <div className="pipeline" role="list" aria-label="Lab pipeline">
        {stages.map((st, i) => (
          <div role="listitem" key={st.title} className="pipeline-cell">
            <StageCell stage={st} index={i} />
          </div>
        ))}
      </div>

      <div className="grid-overview">
        <div className="stack">
        <Panel title="What the extractor found" meta={s?.graphIndex ? <span className="num">{s.graphIndex}</span> : undefined}>
          {s ? (
            <div className="found">
              <div>
                <h3 className="sub">Entities by type</h3>
                <ul className="hbars">
                  {byType.map(([t, n]) => (
                    <li key={t}>
                      <span className="hbar-label">
                        <TypeDot type={t} />
                        {typeLabel(t)}
                      </span>
                      <Bar value={n / typeMax} color={typeColor(t)} />
                      <span className="num">{fmtInt(n)}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="sub">Triples by relationship</h3>
                <ul className="hbars">
                  {byPred.map(([p, v]) => (
                    <li key={p}>
                      <span className="hbar-label mono-label">{predicateLabel(p)}</span>
                      <Bar value={v.triples / predMax} color="var(--teal)" title={`${v.distinct} distinct edges`} />
                      <span className="num">{fmtInt(v.triples)}</span>
                    </li>
                  ))}
                  {unused.map((p) => (
                    <li key={p} className="unused">
                      <span className="hbar-label mono-label">{p}</span>
                      <span className="hbar-none">never extracted</span>
                      <span className="num">0</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <p className="muted">
              Run <code className="inline-code">python scripts/06_explore_graph.py</code> to export the graph summary.
            </p>
          )}
        </Panel>

        <Panel title="Triples per transcript" meta={`${Object.keys(perT).length} of ${coverage.length} processed`}>
          {coverage.length ? (
            <div className="coverage" role="img" aria-label="Triples extracted per transcript">
              {coverage.map((t) => {
                const n = perT[t] ?? 0;
                return (
                  <div key={t} className={n ? "cov-col" : "cov-col empty"} title={`${t}: ${n ? `${fmtInt(n)} triples` : "not in the graph build yet"}`}>
                    <span className="cov-bar" style={{ height: `${Math.max(n ? 6 : 2, (n / perTMax) * 100)}%` }} />
                    <span className="cov-label num">{t.replace(/^FY/, "")}</span>
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="muted">No transcripts processed yet.</p>
          )}
        </Panel>
        </div>

        <div className="stack">
        <Panel title="Most connected" meta="by degree">
          {top.length ? (
            <ol className="toplist">
              {top.map((e) => (
                <li key={e.id}>
                  <a href={entityHref(e.id)}>
                    <TypeDot type={e.type} />
                    <span className="toplist-name">{e.name}</span>
                    <span className="num muted">{e.degree}</span>
                  </a>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted">No entities yet.</p>
          )}
          <p className="small muted panel-foot">
            Degree counts distinct relationships. Open an entity to see each fact and the sentence it came from.
          </p>
        </Panel>

        <Panel title="Script runs" meta={<a href={href("logs")}>All logs</a>}>
          {runs.length ? (
            <table className="table compact">
              <tbody>
                {runs.map((r) => (
                  <tr key={r.name}>
                    <td>
                      <a href={href("logs", r.name)} className="mono-label">
                        {r.name}
                      </a>
                    </td>
                    <td>
                      <Badge tone={r.status === "ok" ? "teal" : r.status === "failed" ? "danger" : "ochre"}>
                        {r.status === "ok" ? "finished" : r.status}
                      </Badge>
                    </td>
                    <td className="num muted nowrap right" title={fmtDate(r.started)}>
                      {fmtShortDate(r.started)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="muted">No run logs in runs/ yet.</p>
          )}
        </Panel>
        </div>
      </div>
    </>
  );
}
