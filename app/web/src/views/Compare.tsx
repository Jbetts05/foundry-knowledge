import { Fragment, useMemo, useState } from "react";
import { artifactUrl, postJson, useArtifact, useManifest } from "../lib/api";
import { computeAggregate, isCorrect, normalizeEval, normalizeResults, normalizeScope, type AggregateN, type ArmResultN, type EvalN, type EvalSourceN, type QuestionN, type ScopeN } from "../lib/evaluation";
import { fmtDate, fmtInt, fmtMs, fmtPct, sortTranscripts } from "../lib/format";
import { href, navigate } from "../lib/router";
import type { EvalArm } from "../types";
import { AnswerGraph } from "../components/AnswerGraph";
import { CodeBlock } from "../components/Code";
import { ChunkCard, HighlightedText } from "../components/Evidence";
import { Badge, Bar, ErrorNote, Load, PageHead, Panel } from "../components/ui";

const BLOG =
  "https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/knowledge-graphs-in-foundry-iq-improve-evidence-recall-with-fewer-tokens/4573663";

const MICROSOFT = "Microsoft's comparison";
const BASELINES = "Search baselines";
const LAB = "Lab experiments";

const LEDE = (
  <>
    Retrieval comparison across <strong>RAG</strong>, <strong>RAG + Entities</strong>, and{" "}
    <strong>RAG + Entities + Topics</strong> (plus hybrid search and call-scoped baselines), following{" "}
    <a href={BLOG} target="_blank" rel="noreferrer">
      Microsoft&rsquo;s Foundry IQ knowledge-graph benchmark
    </a>
    .
  </>
);

const GROUP_NOTES: Record<string, string> = {
  [MICROSOFT]: "Set-ups named as in the post. The graph source enables graph search; the topics variant also requests balanced passage sampling.",
  [BASELINES]: "One Azure AI Search query with no Knowledge Base: what you get without agentic retrieval.",
  [LAB]: "Not in Microsoft's comparison. A model maps the question to earnings calls first, then retrieval is limited to them.",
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
  const studyPath = "experiments/earnings-v2/capacity-evidence.json";
  const thematic = useArtifact<{
    question: string;
    trialsPerArm: number;
    meanEvidenceRecall: Record<string, number>;
    trials: {
      arm: string; found: number; total: number; groundingTokensEstimate: number; reportedKbTokens: number;
      sources: { via: string; rows?: unknown[] }[];
    }[];
  }>(manifest?.artifacts.includes(studyPath) ? studyPath : null);
  return (
    <>
      <PageHead title="Compare" lede={LEDE} />
      {manifest?.artifacts.includes(studyPath) && <Load value={thematic} what="The capacity evidence study">
        {(s) => <Panel title="AI capacity: retrieved evidence" meta={`Refined v2 ontology · ${s.trialsPerArm} trials per method`}>
          <p>{s.question}</p>
          <div className="table-scroll"><table className="table compact">
            <thead><tr><th>Set-up</th><th>Facts found per trial</th><th>Mean evidence recall</th>
              <th>Trials returning graph rows</th><th>Mean grounding tokens (est.)</th><th>Mean KB tokens (reported)</th></tr></thead>
            <tbody>{Object.entries({ kb_plain: "RAG", kb_graph: "RAG + Entities", kb_graph_topics: "RAG + Entities + Topics" }).map(([id, label]) => {
              const rows = s.trials.filter(r => r.arm === id);
              const withGraphRows = rows.filter(r => r.sources.some(src => src.via === "graph" && src.rows?.length)).length;
              const meanTokens = (key: "groundingTokensEstimate" | "reportedKbTokens") =>
                fmtInt(Math.round(rows.reduce((sum, r) => sum + r[key], 0) / rows.length));
              return <tr key={id}><td>{label}</td><td>{rows.map(r => `${r.found}/${r.total}`).join(", ")}</td>
                <td>{fmtPct(s.meanEvidenceRecall[id], 1)}</td><td>{id === "kb_plain" ? "—" : `${withGraphRows}/${rows.length}`}</td>
                <td>{meanTokens("groundingTokensEstimate")}</td>
                <td>{meanTokens("reportedKbTokens")}</td></tr>;
            })}</tbody>
          </table></div>
          <p className="small">Pre-answer evidence recall against 24 transcript-grounded claims (local reconstruction).
            Tokens include grounding plus reported KB planning, reasoning, and graph-search counters.{" "}
            <a href={artifactUrl(studyPath)}>Inspect requests and citations</a>.</p>
        </Panel>}
      </Load>}
      <Load value={raw} what="The retrieval comparison (eval/results.json)" script="08_evaluate">
        {(data) => <CompareBody data={data} selected={selected} />}
      </Load>
      {manifest?.live && <AskYourOwn arms={raw.status === "ok" ? normalizeEval(raw.data).arms : []} />}
    </>
  );
}

type Kind = "share" | "ms" | "tokens";
interface Metric {
  key: keyof AggregateN;
  label: string;
  hint: string;
  kind: Kind;
}

const M: Record<string, Metric> = {
  correct: { key: "correct", label: "Correct", hint: "Share of answers that are fully right (every expected item, no wrong extras on a complete list, a false premise corrected).", kind: "share" },
  tokens: { key: "totalTokens", label: "Tokens", hint: "Mean tokens per question: retrieved text handed to the answer model plus what the Knowledge Base reports for planning, reasoning, and graph_search.", kind: "tokens" },
  recall: { key: "recall", label: "Recall", hint: "Share of expected items the judge found in the answer. Microsoft measures recall on the retrieved documents instead.", kind: "share" },
  precision: { key: "precision", label: "Precision", hint: "Complete-list questions only: of the items the answer listed, the share that were expected.", kind: "share" },
  evidence: { key: "evidenceHit", label: "Evidence", hint: "Share of the expected transcripts that appear in the grounding.", kind: "share" },
  onCall: { key: "scopePrecision", label: "On-call", hint: "Share of grounding passages that come from the calls the question is about.", kind: "share" },
  latency: { key: "latencyMs", label: "Latency", hint: "Mean wall-clock time: retrieval plus answer.", kind: "ms" },
};

function fmtMetric(v: number | null | undefined, kind: Kind) {
  if (v === null || v === undefined) return "—";
  return kind === "share" ? fmtPct(v) : kind === "ms" ? fmtMs(v) : fmtInt(Math.round(v));
}

function heat(v: number | null | undefined): string {
  if (v === null || v === undefined) return "transparent";
  return `color-mix(in srgb, var(--teal) ${Math.round(5 + v * 33)}%, white)`;
}

function CompareBody({ data, selected }: { data: unknown; selected: string | null }) {
  const ev = useMemo(() => normalizeEval(data), [data]);
  if (!ev.questions.length || !ev.arms.length) {
    return <ErrorNote>The results file has no questions or arms yet. Run scripts/08_evaluate.py again.</ErrorNote>;
  }
  const question = selected ? ev.questions.find((q) => q.id === selected) : undefined;
  const inSuite = (q: QuestionN, s: string) => (q.suite.length ? q.suite.includes(s) : s === "main");
  const mainQs = ev.questions.filter((q) => inSuite(q, "main"));
  const stressQs = mainQs.filter((q) => q.benchmark !== "earnings_facts");
  const earningsQs = mainQs.filter((q) => q.benchmark === "earnings_facts");
  const scopeQs = ev.questions.filter((q) => inSuite(q, "scope"));
  const mainArms = ev.arms.filter((a) => a.group === MICROSOFT || a.group === BASELINES || !a.group);
  const labIds = new Set(ev.arms.filter((a) => a.group === LAB).flatMap((a) => [a.id, a.twin ?? ""]));
  const labArms = ev.arms.filter((a) => labIds.has(a.id));
  const detail = question && (
    <QuestionDetail q={question} arms={ev.arms.filter((a) => question.results[a.id])} scope={ev.scopes[question.id]} />
  );
  const hint = <p className="muted small hint-line">Select a question to read each set-up&rsquo;s answer, what the judge credited, and the graph it used.</p>;
  return (
    <div className="stack">
      <ArmTable
        title="Structured stress test"
        meta={
          <>
            {fmtInt(stressQs.length)} questions · analyst rosters and cross-call relationships
            {ev.chatModel && <> · answers by <span className="num">{ev.chatModel}</span></>}
            {ev.generatedAt && <> · {fmtDate(ev.generatedAt)}</>}
          </>
        }
        arms={mainArms}
        questions={stressQs}
        suite="main"
        metrics={[M.correct, M.tokens, M.recall, M.precision, M.evidence, M.latency]}
        byClass
        categories={ev.categories}
        note={<MicrosoftNote />}
      />
      <QuestionMatrix title="Answers per stress-test question" questions={stressQs} arms={mainArms} selected={question?.id ?? null} />
      {question && question.benchmark !== "earnings_facts" && inSuite(question, "main") ? detail : !question && hint}

      {earningsQs.length > 0 && (
        <>
          <ArmTable
            title="Direct earnings questions"
            meta={
              <>
                {fmtInt(earningsQs.length)} questions · one cited transcript per question
                {ev.chatModel && <> · answers by <span className="num">{ev.chatModel}</span></>}
              </>
            }
            arms={mainArms}
            questions={earningsQs}
            suite="main"
            metrics={[M.correct, M.tokens, M.recall, M.precision, M.evidence, M.latency]}
            byClass
            categories={ev.categories}
            note={<p className="panel-note small">A separate, transcript-grounded set of reported results, outlook, and management explanations. Scores here are not pooled with the analyst-heavy stress test or with Microsoft's published benchmark.</p>}
          />
          <QuestionMatrix title="Answers per direct earnings question" questions={earningsQs} arms={mainArms} selected={question?.id ?? null} />
          {question?.benchmark === "earnings_facts" ? detail : null}
        </>
      )}

      {labArms.length > 0 && scopeQs.length > 0 && (
        <section className="stack lab-section" aria-labelledby="lab-head">
          <header className="section-head">
            <h2 id="lab-head">Lab experiments: does picking the calls first help?</h2>
            <p className="muted">
              Not part of Microsoft&rsquo;s comparison. Questions that name a call (&ldquo;the January 2025 call&rdquo;) are answered from the
              whole collection by the set-ups above. Here a model first maps the question to calls from a catalog of call dates, and
              retrieval is limited to those transcripts, the way a person would set a filter. Each experiment sits beside the set-up it
              narrows.
            </p>
          </header>
          <ArmTable
            title="Named-call questions"
            meta={<>{fmtInt(scopeQs.length)} questions</>}
            arms={labArms}
            questions={ev.questions}
            suite="scope"
            metrics={[M.recall, M.precision, M.onCall, M.latency]}
          />
          <ScopeResolver ev={ev} />
          <QuestionMatrix title="Recall per named-call question" questions={scopeQs} arms={labArms} selected={question?.id ?? null} showRecall />
          {question && !inSuite(question, "main") && detail}
        </section>
      )}
    </div>
  );
}

function MicrosoftNote() {
  return (
    <p className="panel-note small">
      Answer correctness on 20 structured relationship questions (analyst rosters, shared connections, source tracing,
      false premises). Open any question to inspect the generated GQL and graph slice.
    </p>
  );
}

function ArmTable({
  title,
  meta,
  note,
  arms,
  questions,
  suite,
  metrics,
  byClass = false,
  categories = [],
}: {
  title: string;
  meta: React.ReactNode;
  note?: React.ReactNode;
  arms: EvalArm[];
  questions: QuestionN[];
  suite: string;
  metrics: Metric[];
  byClass?: boolean;
  categories?: string[];
}) {
  const agg = useMemo(() => Object.fromEntries(arms.map((a) => [a.id, computeAggregate(questions, a.id, suite)])), [arms, questions, suite]);
  const shown = metrics.filter((m) => arms.some((a) => agg[a.id]?.[m.key] !== null && agg[a.id]?.[m.key] !== undefined));
  const present = new Set(byClass ? arms.flatMap((a) => Object.keys(agg[a.id]?.correctByCategory ?? {})) : []);
  const cats = [...categories.filter((c) => present.has(c)), ...[...present].filter((c) => !categories.includes(c))];
  const lead = shown[0]?.key;
  const best = lead ? Math.max(...arms.map((a) => Number(agg[a.id]?.[lead] ?? -1))) : -1;
  const max = (key: keyof AggregateN) => Math.max(1, ...arms.map((a) => Number(agg[a.id]?.[key] ?? 0)));
  const groups = [...new Set(arms.map((a) => a.group ?? ""))];
  const cols = 1 + shown.length + cats.length + 1;
  return (
    <Panel title={title} meta={meta} flush>
      {note}
      <div className="table-scroll">
        <table className="table agg-table">
          <thead>
            <tr>
              <th>Set-up</th>
              {shown.map((m) => (
                <th key={m.key} className="metric-col" title={m.hint}>
                  {m.label}
                </th>
              ))}
              {cats.map((c) => (
                <th key={c} className="right cat-col" title={`Correct answers on "${c}" questions`}>
                  {c}
                </th>
              ))}
              <th className="right" title="Graph queries the Knowledge Base ran across these questions">
                GQL
              </th>
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => (
              <Fragment key={g || "arms"}>
                {g && groups.length > 1 && (
                  <tr className="group-row">
                    <td colSpan={cols}>
                      <span className="group-name">{g}</span>
                      {GROUP_NOTES[g] && <span className="group-note">{GROUP_NOTES[g]}</span>}
                    </td>
                  </tr>
                )}
                {arms
                  .filter((a) => (a.group ?? "") === g)
                  .map((a) => {
                    const ag = agg[a.id];
                    return (
                      <tr key={a.id}>
                        <td className="arm-cell">
                          <div className="arm-label">
                            {a.label}
                            {lead && ag?.[lead] === best && best > 0 && <Badge tone="teal">{`best ${shown[0].label.toLowerCase()}`}</Badge>}
                            {!!ag?.errors && <Badge tone="danger">{`${ag.errors} errors`}</Badge>}
                          </div>
                          <div className="arm-sub">
                            <code className="arm-id">{a.id}</code>
                            <ArmBasis arm={a} />
                          </div>
                          {a.description && <p className="arm-desc">{a.description}</p>}
                        </td>
                        {shown.map((m) => {
                          const v = ag?.[m.key] as number | null | undefined;
                          const scale = m.kind === "share" ? 1 : max(m.key);
                          return (
                            <td key={m.key} className="metric-cell">
                              <span className="num">{fmtMetric(v, m.kind)}</span>
                              {v !== null && v !== undefined && (
                                <Bar value={v / scale} color={m.kind === "share" ? "var(--teal)" : "var(--ochre)"} title={m.hint} />
                              )}
                              {m.key === "correct" && ag?.mainQuestions ? (
                                <span className="metric-sub">
                                  {Math.round((v ?? 0) * ag.mainQuestions)} of {ag.mainQuestions}
                                </span>
                              ) : null}
                              {m.key === "precision" && ag?.listsAnswered && (
                                <span className="metric-sub" title="Complete-list questions the set-up named anything for, and the unexpected items it named across them">
                                  {ag.listsAnswered} answered · {fmtInt(ag.wrongItems ?? 0)} wrong
                                </span>
                              )}
                            </td>
                          );
                        })}
                        {cats.map((c) => {
                          const v = ag?.correctByCategory[c];
                          return (
                            <td key={c} className="num right heat-cell" style={{ background: heat(v) }}>
                              {fmtPct(v)}
                            </td>
                          );
                        })}
                        <td className="num right">{fmtInt(ag?.graphQueries)}</td>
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

function QuestionMatrix({
  title,
  questions,
  arms,
  selected,
  showRecall = false,
}: {
  title: string;
  questions: QuestionN[];
  arms: EvalArm[];
  selected: string | null;
  showRecall?: boolean;
}) {
  return (
    <Panel title={title} meta={showRecall ? "darker = more of the expected answer found" : "✓ fully right (100% recall, no wrong extras) · darker = higher recall"} flush>
      <div className="table-scroll">
        <table className="table matrix">
          <thead>
            <tr>
              <th>Question</th>
              {arms.map((a) => (
                <th key={a.id} className={`center arm-head${a.group === LAB ? " scoped-head" : ""}`} title={[a.group, a.description].filter(Boolean).join(": ")}>
                  {a.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {questions.map((q) => (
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
                    {q.completeList && <Badge title="The expected items are the full answer, so naming items that are not expected counts against it">complete list</Badge>}
                    {q.wrongPremise && <Badge tone="ochre">false premise</Badge>}
                  </span>
                </td>
                {arms.map((a) => {
                  const r = q.results[a.id];
                  const ok = r && !r.error && !showRecall ? isCorrect(q, r) : null;
                  const extras = r && !r.error && q.completeList ? (r.extra?.length ?? 0) : 0;
                  const tip = r?.sameAs
                    ? `No calls picked, so this is ${r.sameAs}'s result`
                    : r && !r.error
                      ? `recall ${fmtPct(r.recall)}${extras ? ` · ${extras} unexpected extra item${extras === 1 ? "" : "s"}` : ""}`
                      : undefined;
                  return (
                    <td
                      key={a.id}
                      className="num center heat-cell"
                      style={{ background: heat(r?.error ? null : r?.recall) }}
                      title={tip}
                    >
                      {!r ? (
                        <span className="dim">—</span>
                      ) : r.error ? (
                        <span className="danger-text">error</span>
                      ) : ok !== null ? (
                        <span className={ok ? "hit-mark" : undefined} aria-label={ok ? "correct" : "not fully correct"}>
                          {ok ? "✓" : extras && r.recall === 1 ? `${fmtPct(r.recall)} (+${extras})` : fmtPct(r.recall)}
                        </span>
                      ) : (
                        fmtPct(r.recall)
                      )}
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
        {q.scoringNote && <p className="small muted">{q.scoringNote}</p>}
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
      <h4 className="label">Calls picked for the lab experiments</h4>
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
  const graphSources = r.sources.filter((s) => s.via === "graph" && s.gql && s.rows?.length);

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
          {!r.error && r.correct !== null && (r.correct ? <Badge tone="teal">correct</Badge> : <Badge>not fully</Badge>)}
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
            <div title="Grounding tokens plus the tokens the Knowledge Base reports">
              <dt>tokens</dt>
              <dd className="num">{fmtInt(r.totalTokens)}</dd>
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

          {graphSources.length > 0 && (
            <div className="arm-sec">
              <h5 className="label">What the graph returned</h5>
              {graphSources.map((s) => (
                <AnswerGraph key={s.key} gql={s.gql!} rows={s.rows!} answer={r.answer} />
              ))}
            </div>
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
        <span className="label">Calls for the lab experiments</span>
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
              ? "No filter: each experiment returns the same as the set-up it narrows."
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
  const [lab, setLab] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<
    { ok: true; arms: EvalArm[]; results: Record<string, ArmResultN>; scope: ScopeN | null } | { ok: false; status: number; error: string } | null
  >(null);

  const ask = async () => {
    setBusy(true);
    const body: Record<string, unknown> = { question, lab };
    if (lab && mode === "all") body.calls = [];
    if (lab && mode === "pick") body.calls = [...picked];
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
  const ready = question.trim() && !busy && !(lab && mode === "pick" && picked.size === 0);

  return (
    <Panel title="Ask your own question" meta={`live · runs Microsoft's three set-ups and the search baselines${lab ? ", plus the lab experiments" : ""}`} className="live-panel">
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
          {busy ? "Asking every set-up…" : "Compare"}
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
      <label className="check lab-toggle small">
        <input type="checkbox" checked={lab} onChange={(e) => setLab(e.target.checked)} /> Also run the lab experiments (pick the calls
        first, then filter)
      </label>
      {lab && <ScopePicker mode={mode} setMode={setMode} picked={picked} setPicked={setPicked} />}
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
