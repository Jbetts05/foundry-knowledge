import { Fragment, useMemo, useState } from "react";
import { postJson, useArtifact, useManifest } from "../lib/api";
import { normalizeEval, normalizeResults, normalizeScope, type AggregateN, type ArmResultN, type EvalN, type EvalSourceN, type QuestionN, type ScopeN } from "../lib/evaluation";
import { fmtDate, fmtInt, fmtMs, fmtPct, sortTranscripts } from "../lib/format";
import { href, navigate } from "../lib/router";
import type { EvalArm } from "../types";
import { CodeBlock } from "../components/Code";
import { ChunkCard, HighlightedText } from "../components/Evidence";
import { Badge, Bar, ErrorNote, Load, PageHead, Panel } from "../components/ui";

const LEDE = (
  <>
    The same questions go to seven retrieval set-ups (&ldquo;arms&rdquo;) in two groups. <strong>Out of the box</strong> arms
    send the question as it is. <strong>Scope first</strong> arms first ask a model which earnings calls the question means
    (from a catalog of call dates), then filter retrieval to those calls, the way a person would pick a filter. The same model
    writes every answer and a judge checks it against a list of expected items: recall is the share it found, and on
    complete-list questions precision is the share of what it listed that was right.
  </>
);

const GROUP_NOTES: Record<string, string> = {
  "Out of the box": "The question goes to the retriever as it is, with no filter. This is what each feature does on its own.",
  "Scope first":
    "A model reads the question and the call catalog and picks the calls it means, or none for the whole collection. Retrieval is then filtered to those calls. With no calls picked, the arm is its out-of-the-box twin.",
};

function basisTone(basis?: string): "teal" | "ochre" | "violet" {
  if (!basis) return "teal";
  if (/^lab extension/i.test(basis)) return "violet";
  if (/preview/i.test(basis)) return "ochre";
  return "teal";
}

function basisShort(basis?: string): string {
  if (!basis) return "documented";
  if (/^lab extension/i.test(basis)) return "lab extension";
  if (/preview/i.test(basis)) return "preview";
  return "documented";
}

function ArmBasis({ arm }: { arm: EvalArm }) {
  if (!arm.basis && !arm.docs) return null;
  return (
    <span className="arm-basis">
      <Badge tone={basisTone(arm.basis)} title={arm.basis}>
        {basisShort(arm.basis)}
      </Badge>
      {arm.docs && (
        <a className="small" href={arm.docs} target="_blank" rel="noreferrer">
          docs ↗
        </a>
      )}
    </span>
  );
}

const scopeText = (calls: string[] | null | undefined) => (!calls ? "—" : calls.length ? calls.join(", ") : "whole collection");

export function Compare({ selected }: { selected: string | null }) {
  const raw = useArtifact<unknown>("eval/results.json");
  const manifest = useManifest();
  return (
    <>
      <PageHead title="Compare" lede={LEDE} />
      <Load value={raw} what="The retrieval comparison (eval/results.json)" script="08_evaluate">
        {(data) => <CompareBody data={data} selected={selected} />}
      </Load>
      {manifest?.live && <AskYourOwn arms={raw.status === "ok" ? normalizeEval(raw.data).arms : []} />}
    </>
  );
}

const METRICS: { key: keyof AggregateN; label: string; hint: string; kind: "share" | "ms" | "tokens" }[] = [
  { key: "recall", label: "Recall", hint: "Share of expected items the judge found in the answer.", kind: "share" },
  { key: "precision", label: "Precision", hint: "Complete-list questions only: of the items the answer listed, the share that were expected. An answer that pads the list with analysts from other calls scores low. Answers that named nothing (\"the sources don't say\") have no precision and are left out: the line below shows how many lists the arm answered and how many wrong items it named in total.", kind: "share" },
  { key: "evidenceHit", label: "Evidence", hint: "Share of the expected transcripts that appear in the grounding.", kind: "share" },
  { key: "scopePrecision", label: "On-call", hint: "Share of grounding passages that come from the calls the question is about.", kind: "share" },
  { key: "latencyMs", label: "Latency", hint: "Mean wall-clock time: retrieval plus answer.", kind: "ms" },
  { key: "groundingTokens", label: "Grounding", hint: "Mean tokens of retrieved text handed to the answer model.", kind: "tokens" },
  { key: "kbTokens", label: "KB tokens", hint: "Mean tokens the knowledge base reports in its activity (query planning plus agentic reasoning). Its graph_search model call reports none, so graph arms are under-counted.", kind: "tokens" },
];

function fmtMetric(v: number | null | undefined, kind: "share" | "ms" | "tokens") {
  if (v === null || v === undefined) return "—";
  return kind === "share" ? fmtPct(v) : kind === "ms" ? fmtMs(v) : fmtInt(Math.round(v));
}

function heat(v: number | null | undefined): string {
  if (v === null || v === undefined) return "transparent";
  return `color-mix(in srgb, var(--teal) ${Math.round(8 + v * 62)}%, white)`;
}

function CompareBody({ data, selected }: { data: unknown; selected: string | null }) {
  const ev = useMemo(() => normalizeEval(data), [data]);
  if (!ev.questions.length || !ev.arms.length) {
    return <ErrorNote>The results file has no questions or arms yet. Run scripts/08_evaluate.py again.</ErrorNote>;
  }
  const question = selected ? ev.questions.find((q) => q.id === selected) : undefined;
  return (
    <div className="stack">
      <AggregateTable ev={ev} />
      <ScopeResolver ev={ev} />
      <QuestionMatrix ev={ev} selected={question?.id ?? null} />
      {question ? (
        <QuestionDetail q={question} arms={ev.arms} scope={ev.scopes[question.id]} />
      ) : (
        <p className="muted small hint-line">Select a question above to read every arm&rsquo;s answer, what the judge credited, and the sources behind it.</p>
      )}
    </div>
  );
}

function AggregateTable({ ev }: { ev: EvalN }) {
  const max = (key: keyof AggregateN) => Math.max(1, ...ev.arms.map((a) => Number(ev.aggregate[a.id]?.[key] ?? 0)));
  const shown = METRICS.filter((m) => ev.arms.some((a) => ev.aggregate[a.id]?.[m.key] !== null && ev.aggregate[a.id]?.[m.key] !== undefined));
  const present = new Set(ev.arms.flatMap((a) => Object.keys(ev.aggregate[a.id]?.byCategory ?? {})));
  const categories = [...ev.categories.filter((c) => present.has(c)), ...[...present].filter((c) => !ev.categories.includes(c))];
  const best = Math.max(...ev.arms.map((a) => ev.aggregate[a.id]?.recall ?? -1));
  const groups = [...new Set(ev.arms.map((a) => a.group ?? ""))];
  const cols = 2 + shown.length + categories.length;
  return (
    <Panel
      title="Arms at a glance"
      meta={
        <>
          {fmtInt(ev.questions.length)} questions{ev.chatModel && <> · answers by <span className="num">{ev.chatModel}</span></>}
          {ev.generatedAt && <> · {fmtDate(ev.generatedAt)}</>}
        </>
      }
      flush
    >
      <div className="table-scroll">
        <table className="table agg-table">
          <thead>
            <tr>
              <th>Arm</th>
              {shown.map((m) => (
                <th key={m.key} className="metric-col" title={m.hint}>
                  {m.label}
                </th>
              ))}
              {categories.map((c) => (
                <th key={c} className="right cat-col" title={`Mean recall on "${c}" questions`}>
                  {c}
                </th>
              ))}
              <th className="right" title="Graph queries issued across all questions">
                GQL
              </th>
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => (
              <Fragment key={g || "arms"}>
                {g && (
                  <tr className="group-row">
                    <td colSpan={cols}>
                      <span className="group-name">{g}</span>
                      {GROUP_NOTES[g] && <span className="group-note">{GROUP_NOTES[g]}</span>}
                    </td>
                  </tr>
                )}
                {ev.arms
                  .filter((a) => (a.group ?? "") === g)
                  .map((a) => {
                    const agg = ev.aggregate[a.id];
                    return (
                      <tr key={a.id}>
                        <td className="arm-cell">
                          <div className="arm-label">
                            {a.label}
                            {agg?.recall !== null && agg?.recall === best && best > 0 && <Badge tone="teal">best recall</Badge>}
                            {!!agg?.errors && <Badge tone="danger">{`${agg.errors} errors`}</Badge>}
                          </div>
                          <div className="arm-sub">
                            <code className="arm-id">{a.id}</code>
                            <ArmBasis arm={a} />
                          </div>
                          {a.description && <p className="arm-desc">{a.description}</p>}
                        </td>
                        {shown.map((m) => {
                          const v = agg?.[m.key] as number | null | undefined;
                          const scale = m.kind === "share" ? 1 : max(m.key);
                          return (
                            <td key={m.key} className="metric-cell">
                              <span className="num">{fmtMetric(v, m.kind)}</span>
                              {v !== null && v !== undefined && (
                                <Bar value={v / scale} color={m.kind === "share" ? "var(--teal)" : "var(--ochre)"} title={m.hint} />
                              )}
                              {m.key === "precision" && agg?.listsAnswered && (
                                <span className="metric-sub" title="Complete-list questions the arm named anything for, and the unexpected items it named across them">
                                  {agg.listsAnswered} answered · {fmtInt(agg.wrongItems ?? 0)} wrong
                                </span>
                              )}
                            </td>
                          );
                        })}
                        {categories.map((c) => {
                          const v = agg?.byCategory[c];
                          return (
                            <td key={c} className="num right heat-cell" style={{ background: heat(v) }}>
                              {fmtPct(v)}
                            </td>
                          );
                        })}
                        <td className="num right">{fmtInt(agg?.graphQueries)}</td>
                      </tr>
                    );
                  })}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function ScopeResolver({ ev }: { ev: EvalN }) {
  const rows = ev.questions.map((q) => [q, ev.scopes[q.id]] as const).filter(([, s]) => !!s);
  if (!rows.length) return null;
  const judged = rows.filter(([, s]) => s.correct !== null);
  const right = judged.filter(([, s]) => s.correct).length;
  const ms = rows.map(([, s]) => s.ms).filter((x): x is number => x !== null);
  const meanMs = ms.length ? ms.reduce((a, b) => a + b, 0) / ms.length : null;
  return (
    <Panel
      title="Scope resolver"
      meta={
        <>
          {judged.length > 0 && (
            <>
              <span className="num">
                {right}/{judged.length}
              </span>{" "}
              scopes as expected
            </>
          )}
          {meanMs !== null && (
            <>
              {" "}
              · mean <span className="num">{fmtMs(meanMs)}</span>
            </>
          )}
        </>
      }
      flush
    >
      <p className="panel-note small">
        Before a scope-first arm retrieves, one model call reads the question and the call catalog (each call&rsquo;s fiscal quarter
        and the date it was held) and returns the calls it means. Questions about a period map to those calls; questions about the
        whole history map to none, so the arm searches everything. This is the step a real assistant needs, because people say
        &ldquo;the January call&rdquo;, not a file name.
      </p>
      <div className="table-scroll">
        <table className="table compact scope-table">
          <thead>
            <tr>
              <th>Question</th>
              <th>Expected scope</th>
              <th>Resolved scope</th>
              <th className="right">Time</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([q, s]) => (
              <tr key={q.id}>
                <td className="q-cell">
                  <a href={href("compare", q.id)}>
                    <span className="num q-id">{q.id}</span>
                    <span className="q-text">{q.question}</span>
                  </a>
                  {s.reason && <p className="small muted scope-reason">{s.reason}</p>}
                </td>
                <td className="num small">{scopeText(s.expected ?? q.expectedScope)}</td>
                <td className="num small">
                  {s.correct !== null && (
                    <span className={s.correct ? "hit-mark" : "miss-mark"} aria-label={s.correct ? "as expected" : "not as expected"}>
                      {s.correct ? "✓" : "✗"}
                    </span>
                  )}{" "}
                  {scopeText(s.calls)}
                </td>
                <td className="num right small">{fmtMs(s.ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function QuestionMatrix({ ev, selected }: { ev: EvalN; selected: string | null }) {
  return (
    <Panel title="Recall per question" meta="darker = more of the expected answer found" flush>
      <div className="table-scroll">
        <table className="table matrix">
          <thead>
            <tr>
              <th>Question</th>
              {ev.arms.map((a) => (
                <th key={a.id} className={`center arm-head${a.group === "Scope first" ? " scoped-head" : ""}`} title={[a.group, a.description].filter(Boolean).join(": ")}>
                  {a.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ev.questions.map((q) => (
              <tr
                key={q.id}
                className={q.id === selected ? "selected" : ""}
                onClick={() => navigate("compare", q.id === selected ? null : q.id)}
              >
                <td className="q-cell">
                  <a href={q.id === selected ? href("compare") : href("compare", q.id)} onClick={(e) => e.stopPropagation()}>
                    <span className="num q-id">{q.id}</span>
                    <span className="q-text">{q.question}</span>
                  </a>
                  <span className="q-tags">
                    {q.kind && <Badge>{q.kind}</Badge>}
                    {q.completeList && <Badge title="The expected items are the full answer, so precision is scored too">complete list</Badge>}
                    {q.wrongPremise && <Badge tone="ochre">wrong premise</Badge>}
                  </span>
                </td>
                {ev.arms.map((a) => {
                  const r = q.results[a.id];
                  return (
                    <td
                      key={a.id}
                      className="num center heat-cell"
                      style={{ background: heat(r?.error ? null : r?.recall) }}
                      title={r?.sameAs ? `No calls picked, so this is ${r.sameAs}'s result` : undefined}
                    >
                      {!r ? <span className="dim">—</span> : r.error ? <span className="danger-text">error</span> : fmtPct(r.recall)}
                      {r?.sameAs && <span className="same-mark">=</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function QuestionDetail({ q, arms, scope }: { q: QuestionN; arms: EvalArm[]; scope?: ScopeN }) {
  return (
    <Panel
      title={
        <>
          <span className="num">{q.id}</span> in detail
        </>
      }
      actions={
        <a className="btn btn-ghost btn-sm" href={href("compare")}>
          Close
        </a>
      }
    >
      <h3 className="question">{q.question}</h3>
      <div className="q-meta">
        {q.kind && <Badge>{q.kind}</Badge>}
        {q.hops !== null && <Badge>{`${q.hops} ${q.hops === 1 ? "hop" : "hops"}`}</Badge>}
        {q.completeList && <Badge title="Precision is scored: listing items that are not expected counts against the answer">complete list</Badge>}
        {q.wrongPremise && <Badge tone="ochre">wrong premise: a good answer corrects it</Badge>}
        {q.expectedEvidence.length > 0 && (
          <span className="small muted">
            evidence expected in <span className="num">{sortTranscripts(q.expectedEvidence).join(", ")}</span>
          </span>
        )}
      </div>
      {q.expected.length > 0 && (
        <div className="expected">
          <h4 className="label">Expected items</h4>
          <div className="chip-row">
            {q.expected.map((x) => (
              <span key={x} className="expected-chip">
                {x}
              </span>
            ))}
          </div>
        </div>
      )}
      {scope && <ScopeLine scope={scope} expected={scope.expected ?? q.expectedScope} />}
      <ArmsGrid arms={arms} results={q.results} expected={q.expected} expectedEvidence={q.expectedEvidence} completeList={q.completeList} />
    </Panel>
  );
}

function ScopeLine({ scope, expected }: { scope: ScopeN; expected?: string[] | null }) {
  const who = scope.source === "user" ? "You picked" : "The resolver picked";
  return (
    <div className="scope-line">
      <h4 className="label">Scope for the scope-first arms</h4>
      <p className="small">
        {who} <span className="num strong">{scopeText(scope.calls)}</span>
        {scope.ms !== null && scope.source !== "user" && <span className="muted"> in {fmtMs(scope.ms)}</span>}
        {expected && (
          <>
            {" "}
            · expected <span className="num">{scopeText(expected)}</span>{" "}
            {scope.correct !== null && (scope.correct ? <Badge tone="teal">as expected</Badge> : <Badge tone="danger">not as expected</Badge>)}
          </>
        )}
      </p>
      {scope.reason && <p className="small muted">{scope.reason}</p>}
    </div>
  );
}

function ArmsGrid({
  arms,
  results,
  expected,
  expectedEvidence,
  completeList = false,
}: {
  arms: EvalArm[];
  results: Record<string, ArmResultN>;
  expected: string[];
  expectedEvidence: string[];
  completeList?: boolean;
}) {
  const list = arms.filter((a) => results[a.id]);
  if (!list.length) return <p className="muted small">No arm produced a result for this question.</p>;
  return (
    <div className="arms-grid">
      {list.map((a) => (
        <ArmCard key={a.id} arm={a} twin={arms.find((t) => t.id === a.twin)} r={results[a.id]} expected={expected} expectedEvidence={expectedEvidence} completeList={completeList} />
      ))}
    </div>
  );
}

function inlineMarkdown(text: string) {
  // Answers are short markdown; bold is the only inline mark worth rendering here.
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : <Fragment key={i}>{part}</Fragment>,
  );
}

function ArmCard({
  arm,
  twin,
  r,
  expected,
  expectedEvidence,
  completeList,
}: {
  arm: EvalArm;
  twin?: EvalArm;
  r: ArmResultN;
  expected: string[];
  expectedEvidence: string[];
  completeList: boolean;
}) {
  const [openSource, setOpenSource] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const wanted = new Set(expectedEvidence);
  const byVia = new Map<string, number>();
  for (const s of r.sources) byVia.set(s.via, (byVia.get(s.via) ?? 0) + 1);
  const sources = showAll ? r.sources : r.sources.slice(0, 12);
  const open = r.sources.find((s) => s.key === openSource);

  return (
    <article className="arm-card">
      <header className="arm-card-head">
        <div>
          <h4>{arm.label}</h4>
          <div className="arm-sub">
            <code className="arm-id">{arm.id}</code>
            {arm.group && <span className="small muted">{arm.group}</span>}
            <ArmBasis arm={arm} />
          </div>
        </div>
        <div className="arm-recall">
          <span className="num big">{r.error ? "—" : fmtPct(r.recall)}</span>
          <span className="label">recall</span>
        </div>
      </header>
      {r.sameAs && (
        <p className="same-note small">
          No calls picked, so there was nothing to filter: this is the <strong>{twin?.label ?? r.sameAs}</strong> result, plus the
          time the resolver took.
        </p>
      )}

      {r.error ? (
        <ErrorNote>{r.error}</ErrorNote>
      ) : (
        <>
          <dl className="arm-metrics">
            {completeList && r.precision !== null && (
              <div title="Of the items listed, the share that were expected">
                <dt>precision</dt>
                <dd className="num">{fmtPct(r.precision)}</dd>
              </div>
            )}
            <div>
              <dt>evidence</dt>
              <dd className="num">{fmtPct(r.evidenceHit)}</dd>
            </div>
            <div>
              <dt>on-call</dt>
              <dd className="num">{fmtPct(r.scopePrecision)}</dd>
            </div>
            <div
              title={
                r.retrievalMs !== null
                  ? `retrieval ${fmtMs(r.retrievalMs)}${r.scopeMs ? ` (of which scope ${fmtMs(r.scopeMs)})` : ""} + answer ${fmtMs(r.answerMs)}`
                  : undefined
              }
            >
              <dt>latency</dt>
              <dd className="num">{fmtMs(r.latencyMs)}</dd>
            </div>
            <div>
              <dt>grounding</dt>
              <dd className="num">{fmtInt(r.groundingTokens)}</dd>
            </div>
            {r.premiseHandled !== null && (
              <div>
                <dt>premise</dt>
                <dd>{r.premiseHandled ? <Badge tone="teal">corrected</Badge> : <Badge tone="danger">accepted</Badge>}</dd>
              </div>
            )}
            {r.scope && (
              <div>
                <dt>scope</dt>
                <dd className="num">{r.scope}</dd>
              </div>
            )}
          </dl>

          {expected.length > 0 && (
            <ul className="covered">
              {expected.map((x, i) => {
                const ok = r.covered[i];
                return (
                  <li key={x} className={ok ? "hit" : "miss"}>
                    <span className="mark-icon" aria-label={ok ? "found" : "missed"}>
                      {ok ? "✓" : "✗"}
                    </span>
                    {x}
                  </li>
                );
              })}
            </ul>
          )}
          {r.extra && r.extra.length > 0 && (
            <p className="extras small">
              <span className="label">Not expected</span> {r.extra.join(", ")}
            </p>
          )}

          <div className="answer">{inlineMarkdown(r.answer || "(no answer)")}</div>
          {r.judgeNotes && (
            <p className="judge small">
              <span className="label">Judge</span> {r.judgeNotes}
            </p>
          )}

          {r.graphQueries.length > 0 && (
            <div className="arm-sec">
              <h5 className="label">Graph queries ({r.graphQueries.length})</h5>
              {r.graphQueries.map((g, i) => (
                <div key={i} className="gq">
                  {g.question && <p className="small muted">&ldquo;{g.question}&rdquo;</p>}
                  <CodeBlock code={g.gql} lang="gql" className="gql small-code" />
                  <div className="gq-meta small">
                    {g.outcome && <Badge tone={/success/i.test(g.outcome) ? "teal" : "danger"}>{g.outcome}</Badge>}
                    {g.elapsedMs !== undefined && <span className="num muted">{fmtMs(g.elapsedMs)}</span>}
                  </div>
                  {g.warning && <p className="small warn-text">{g.warning}</p>}
                </div>
              ))}
            </div>
          )}

          <div className="arm-sec">
            <h5 className="label">
              Sources ({r.sources.length})
              <span className="via-counts">
                {[...byVia.entries()].map(([via, n]) => (
                  <span key={via} className={`via via-${via}`}>
                    {via} {n}
                  </span>
                ))}
              </span>
            </h5>
            <div className="source-chips">
              {sources.map((s) => (
                <button
                  key={s.key}
                  type="button"
                  className={["src-chip", `via-${s.via}`, s.transcript && wanted.has(s.transcript) ? "on-call" : "", openSource === s.key ? "open" : ""].join(" ")}
                  onClick={() => setOpenSource(openSource === s.key ? null : s.key)}
                  aria-expanded={openSource === s.key}
                  title={s.transcript && wanted.has(s.transcript) ? "From a call the question is about" : undefined}
                >
                  {s.via === "graph" ? "GQL rows" : s.key}
                </button>
              ))}
              {r.sources.length > 12 && (
                <button type="button" className="link-btn small" onClick={() => setShowAll(!showAll)}>
                  {showAll ? "fewer" : `+${r.sources.length - 12} more`}
                </button>
              )}
            </div>
            {open && <SourceDetail s={open} terms={expected} onClose={() => setOpenSource(null)} />}
          </div>
        </>
      )}
    </article>
  );
}

function SourceDetail({ s, terms, onClose }: { s: EvalSourceN; terms: string[]; onClose: () => void }) {
  if (s.via === "graph" || s.rows) {
    const cols = s.columns ?? [...new Set((s.rows ?? []).flatMap((r) => Object.keys(r)))];
    return (
      <div className="chunk-card">
        <div className="chunk-head">
          <span className="chunk-key num">graph result</span>
          <span className="muted small">{fmtInt(s.rows?.length ?? 0)} rows</span>
          <button type="button" className="chunk-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>
        <div className="chunk-body">
          {s.gql && <CodeBlock code={s.gql} lang="gql" className="small-code" />}
          {s.rows?.length ? (
            <table className="table compact">
              <thead>
                <tr>
                  {cols.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {s.rows.slice(0, 50).map((row, i) => (
                  <tr key={i}>
                    {cols.map((c) => (
                      <td key={c}>{row[c] === null || row[c] === undefined ? "—" : String(row[c])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            s.text && <HighlightedText text={s.text} terms={terms} />
          )}
        </div>
      </div>
    );
  }
  return <ChunkCard chunkKey={s.key} text={s.text} terms={terms} onClose={onClose} />;
}

interface CallEntry {
  id: string;
  fiscalYear: number;
  quarter: number;
  label: string;
  covers: string;
  heldOn: string | null;
}

const EXAMPLES = [
  "Which analysts asked questions on Microsoft's January 2025 earnings call?",
  "What did Microsoft say about AI capacity on the most recent call?",
  "Which analysts have asked about Copilot, and on which calls?",
  "What did Amy Hood say about Azure growth in calendar 2024?",
];

type ScopeMode = "auto" | "all" | "pick";

// "2025-01-29" -> "Jan 2025": the month people use when they name a call.
const callMonth = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });

function ScopePicker({ mode, setMode, picked, setPicked }: { mode: ScopeMode; setMode: (m: ScopeMode) => void; picked: Set<string>; setPicked: (s: Set<string>) => void }) {
  const raw = useArtifact<{ calls?: CallEntry[] }>("calls.json");
  const calls = raw.status === "ok" ? raw.data.calls ?? [] : [];
  const years = [...new Set(calls.map((c) => c.fiscalYear))].sort((a, b) => b - a);
  const toggle = (id: string) => {
    const next = new Set(picked);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setPicked(next);
  };
  return (
    <div className="scope-picker">
      <div className="scope-modes">
        <span className="label">Scope for the scope-first arms</span>
        <div className="seg" role="radiogroup" aria-label="Scope">
          {(
            [
              ["auto", "Resolver decides"],
              ["all", "Whole collection"],
              ["pick", "Pick calls"],
            ] as const
          ).map(([m, label]) => (
            <button key={m} type="button" role="radio" aria-checked={mode === m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>
              {label}
            </button>
          ))}
        </div>
        <span className="small muted">
          {mode === "auto"
            ? "A model reads your question and the call catalog and picks the calls it means."
            : mode === "all"
              ? "No filter: the scope-first arms return the same as their twins."
              : `${picked.size} ${picked.size === 1 ? "call" : "calls"} picked, as a person would in a filter.`}
        </span>
      </div>
      {mode === "pick" && (
        <div className="call-grid" role="group" aria-label="Earnings calls by fiscal year">
          <span />
          {[1, 2, 3, 4].map((q) => (
            <span key={q} className="label center">
              Q{q}
            </span>
          ))}
          {years.map((fy) => (
            <Fragment key={fy}>
              <span className="num small call-year">FY{String(fy % 100).padStart(2, "0")}</span>
              {[1, 2, 3, 4].map((q) => {
                const c = calls.find((x) => x.fiscalYear === fy && x.quarter === q);
                if (!c) return <span key={q} />;
                const on = picked.has(c.id);
                return (
                  <button
                    key={q}
                    type="button"
                    className={`call-cell${on ? " on" : ""}`}
                    aria-pressed={on}
                    onClick={() => toggle(c.id)}
                    title={`${c.label}: covers ${c.covers}${c.heldOn ? `, call held ${c.heldOn}` : ""}`}
                  >
                    {c.heldOn ? callMonth(c.heldOn) : c.id}
                  </button>
                );
              })}
            </Fragment>
          ))}
        </div>
      )}
    </div>
  );
}

function AskYourOwn({ arms }: { arms: EvalArm[] }) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<ScopeMode>("auto");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<
    { ok: true; arms: EvalArm[]; results: Record<string, ArmResultN>; scope: ScopeN | null } | { ok: false; status: number; error: string } | null
  >(null);

  const ask = async () => {
    setBusy(true);
    const body: Record<string, unknown> = { question };
    if (mode === "all") body.calls = [];
    if (mode === "pick") body.calls = [...picked];
    const res = await postJson<Record<string, unknown>>("/api/live/compare", body);
    if (res.ok) {
      const data = res.data;
      const results = normalizeResults(data.results ?? data);
      const declared = Array.isArray(data.arms) ? (normalizeEval({ arms: data.arms }).arms as EvalArm[]) : arms;
      const known = new Set(declared.map((a) => a.id));
      setResult({
        ok: true,
        arms: [...declared, ...Object.keys(results).filter((id) => !known.has(id)).map((id) => ({ id, label: id }))],
        results,
        scope: normalizeScope(data.scope),
      });
    } else setResult({ ok: false, status: res.status, error: res.error });
    setBusy(false);
  };
  const ready = question.trim() && !busy && !(mode === "pick" && picked.size === 0);

  return (
    <Panel title="Ask your own question" meta="live · runs all seven arms against the deployed indexes" className="live-panel">
      <div className="ask-row">
        <input
          className="input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && ready && void ask()}
          placeholder="e.g. Which analysts asked about Azure on the January 2025 call?"
          aria-label="Your question"
        />
        <button type="button" className="btn btn-primary" onClick={ask} disabled={!ready}>
          {busy ? "Asking every arm…" : "Compare"}
        </button>
      </div>
      <div className="examples">
        <span className="small muted">Try</span>
        {EXAMPLES.map((x) => (
          <button key={x} type="button" className="link-btn small example" onClick={() => setQuestion(x)}>
            {x}
          </button>
        ))}
      </div>
      <ScopePicker mode={mode} setMode={setMode} picked={picked} setPicked={setPicked} />
      {result && !result.ok && (
        result.status === 501 ? (
          <div className="notice">
            <strong>Live queries are off.</strong> This deployment serves the saved results only; browse the questions above.{" "}
            <span className="muted small">({result.error})</span>
          </div>
        ) : (
          <ErrorNote>
            {result.status ? `HTTP ${result.status}: ` : ""}
            {result.error}
          </ErrorNote>
        )
      )}
      {result?.ok && (
        <>
          {result.scope && <ScopeLine scope={result.scope} />}
          <ArmsGrid arms={result.arms} results={result.results} expected={[]} expectedEvidence={[]} />
        </>
      )}
    </Panel>
  );
}
