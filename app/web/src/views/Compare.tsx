import { Fragment, useMemo, useState } from "react";
import { postJson, useArtifact, useManifest } from "../lib/api";
import { normalizeEval, normalizeResults, type AggregateN, type ArmResultN, type EvalN, type EvalSourceN, type QuestionN } from "../lib/evaluation";
import { fmtDate, fmtInt, fmtMs, fmtPct, sortTranscripts } from "../lib/format";
import { href, navigate } from "../lib/router";
import type { EvalArm } from "../types";
import { CodeBlock } from "../components/Code";
import { ChunkCard, HighlightedText } from "../components/Evidence";
import { Badge, Bar, ErrorNote, Load, PageHead, Panel } from "../components/ui";

const LEDE = (
  <>
    The same questions go to several retrieval set-ups (&ldquo;arms&rdquo;). Each arm retrieves its own grounding, the same
    model writes an answer from it, and a judge model checks the answer against a list of expected items. Recall is the
    share of those items the answer got right; the other columns show where the grounding came from and what it cost.
  </>
);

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
      <QuestionMatrix ev={ev} selected={question?.id ?? null} />
      {question ? (
        <QuestionDetail q={question} arms={ev.arms} />
      ) : (
        <p className="muted small hint-line">Select a question above to read every arm&rsquo;s answer, what the judge credited, and the sources behind it.</p>
      )}
    </div>
  );
}

function AggregateTable({ ev }: { ev: EvalN }) {
  const max = (key: keyof AggregateN) => Math.max(1, ...ev.arms.map((a) => Number(ev.aggregate[a.id]?.[key] ?? 0)));
  const shown = METRICS.filter((m) => ev.arms.some((a) => ev.aggregate[a.id]?.[m.key] !== null && ev.aggregate[a.id]?.[m.key] !== undefined));
  const categories = [...new Set(ev.arms.flatMap((a) => Object.keys(ev.aggregate[a.id]?.byCategory ?? {})))];
  const best = Math.max(...ev.arms.map((a) => ev.aggregate[a.id]?.recall ?? -1));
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
            {ev.arms.map((a) => {
              const agg = ev.aggregate[a.id];
              return (
                <tr key={a.id}>
                  <td className="arm-cell">
                    <div className="arm-label">
                      {a.label}
                      {agg?.recall !== null && agg?.recall === best && best > 0 && <Badge tone="teal">best recall</Badge>}
                      {!!agg?.errors && <Badge tone="danger">{`${agg.errors} errors`}</Badge>}
                    </div>
                    <code className="arm-id">{a.id}</code>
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
                <th key={a.id} className="center arm-head" title={a.description}>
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
                    {q.wrongPremise && <Badge tone="ochre">wrong premise</Badge>}
                  </span>
                </td>
                {ev.arms.map((a) => {
                  const r = q.results[a.id];
                  return (
                    <td key={a.id} className="num center heat-cell" style={{ background: heat(r?.error ? null : r?.recall) }}>
                      {!r ? <span className="dim">—</span> : r.error ? <span className="danger-text">error</span> : fmtPct(r.recall)}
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

function QuestionDetail({ q, arms }: { q: QuestionN; arms: EvalArm[] }) {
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
      <ArmsGrid arms={arms} results={q.results} expected={q.expected} expectedEvidence={q.expectedEvidence} />
    </Panel>
  );
}

function ArmsGrid({ arms, results, expected, expectedEvidence }: { arms: EvalArm[]; results: Record<string, ArmResultN>; expected: string[]; expectedEvidence: string[] }) {
  const list = arms.filter((a) => results[a.id]);
  if (!list.length) return <p className="muted small">No arm produced a result for this question.</p>;
  return (
    <div className="arms-grid">
      {list.map((a) => (
        <ArmCard key={a.id} arm={a} r={results[a.id]} expected={expected} expectedEvidence={expectedEvidence} />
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

function ArmCard({ arm, r, expected, expectedEvidence }: { arm: EvalArm; r: ArmResultN; expected: string[]; expectedEvidence: string[] }) {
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
          <code className="arm-id">{arm.id}</code>
        </div>
        <div className="arm-recall">
          <span className="num big">{r.error ? "—" : fmtPct(r.recall)}</span>
          <span className="label">recall</span>
        </div>
      </header>

      {r.error ? (
        <ErrorNote>{r.error}</ErrorNote>
      ) : (
        <>
          <dl className="arm-metrics">
            <div>
              <dt>evidence</dt>
              <dd className="num">{fmtPct(r.evidenceHit)}</dd>
            </div>
            <div>
              <dt>on-call</dt>
              <dd className="num">{fmtPct(r.scopePrecision)}</dd>
            </div>
            <div title={r.retrievalMs !== null ? `retrieval ${fmtMs(r.retrievalMs)} + answer ${fmtMs(r.answerMs)}` : undefined}>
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

function AskYourOwn({ arms }: { arms: EvalArm[] }) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: true; arms: EvalArm[]; results: Record<string, ArmResultN> } | { ok: false; status: number; error: string } | null>(null);

  const ask = async () => {
    setBusy(true);
    const res = await postJson<Record<string, unknown>>("/api/live/compare", { question });
    if (res.ok) {
      const body = res.data;
      const results = normalizeResults(body.results ?? body);
      const declared = Array.isArray(body.arms) ? (body.arms as EvalArm[]) : arms;
      const known = new Set(declared.map((a) => a.id));
      setResult({ ok: true, arms: [...declared, ...Object.keys(results).filter((id) => !known.has(id)).map((id) => ({ id, label: id }))], results });
    } else setResult({ ok: false, status: res.status, error: res.error });
    setBusy(false);
  };

  return (
    <Panel title="Ask your own question" meta="live · runs every arm against the deployed indexes" className="live-panel">
      <div className="ask-row">
        <input
          className="input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && question.trim() && !busy && void ask()}
          placeholder="e.g. Which analysts asked about Azure growth in FY24?"
          aria-label="Your question"
        />
        <button type="button" className="btn btn-primary" onClick={ask} disabled={busy || !question.trim()}>
          {busy ? "Asking every arm…" : "Compare"}
        </button>
      </div>
      {result && !result.ok && (
        result.status === 501 ? (
          <div className="notice">
            <strong>Not wired up yet.</strong> Live comparison is added by the scripts/08 integration; until then, browse the
            saved questions above. <span className="muted small">({result.error})</span>
          </div>
        ) : (
          <ErrorNote>
            {result.status ? `HTTP ${result.status}: ` : ""}
            {result.error}
          </ErrorNote>
        )
      )}
      {result?.ok && <ArmsGrid arms={result.arms} results={result.results} expected={[]} expectedEvidence={[]} />}
    </Panel>
  );
}
