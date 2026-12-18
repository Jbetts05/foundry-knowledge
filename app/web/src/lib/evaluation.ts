import type { EvalArm } from "../types";

// artifacts/eval/results.json has been written in two shapes: the one in the app brief
// (camelCase, "kind", "expected", aggregate.recall) and the one scripts/08_evaluate.py writes
// (snake_case question fields, "category", aggregate.meanRecall, extra timing fields, graph sources
// carrying their GQL and rows). Everything is normalised here so the view only sees one shape.

export interface EvalSourceN {
  key: string;
  transcript: string | null;
  text: string | null;
  via: string;
  gql?: string;
  columns?: string[];
  rows?: Record<string, unknown>[];
}

export interface GraphQueryN {
  gql: string;
  question?: string;
  outcome?: string;
  warning?: string;
  elapsedMs?: number;
}

export interface ArmResultN {
  answer: string;
  covered: boolean[];
  recall: number | null;
  precision: number | null;
  extra: string[] | null;
  premiseHandled: boolean | null;
  evidenceHit: number | null;
  scopePrecision: number | null;
  sources: EvalSourceN[];
  graphQueries: GraphQueryN[];
  latencyMs: number | null;
  retrievalMs: number | null;
  answerMs: number | null;
  groundingTokens: number | null;
  kbTokens: number | null;
  totalTokens: number | null;
  correct: boolean | null;
  judgeNotes: string | null;
  scope: string | null;
  scopeMs: number | null;
  sameAs: string | null;
  error: string | null;
}

// Which calls the scope resolver (or the person asking) chose for a question. [] = whole collection.
export interface ScopeN {
  calls: string[];
  reason: string | null;
  ms: number | null;
  source: string | null;
  expected: string[] | null;
  correct: boolean | null;
}

export interface QuestionN {
  id: string;
  question: string;
  kind: string | null;
  expected: string[];
  expectedEvidence: string[];
  expectedScope: string[] | null;
  completeList: boolean;
  wrongPremise: boolean;
  hops: number | null;
  benchmark: string | null;
  scoringNote: string | null;
  suite: string[];
  period: string | null;
  results: Record<string, ArmResultN>;
}

export interface AggregateN {
  questions: number | null;
  errors: number;
  mainQuestions: number | null;
  correct: number | null;
  correctByCategory: Record<string, number | null>;
  totalTokens: number | null;
  recall: number | null;
  precision: number | null;
  listsAnswered: string | null;
  wrongItems: number | null;
  evidenceHit: number | null;
  scopePrecision: number | null;
  latencyMs: number | null;
  groundingTokens: number | null;
  kbTokens: number | null;
  premiseHandled: string | null;
  graphQueries: number | null;
  byCategory: Record<string, number | null>;
}

export interface EvalN {
  generatedAt: string | null;
  chatModel: string | null;
  embeddingModel: string | null;
  arms: EvalArm[];
  categories: string[];
  suites: Record<string, string[]>;
  questions: QuestionN[];
  scopes: Record<string, ScopeN>;
  aggregate: Record<string, AggregateN>;
}

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : typeof v === "boolean" ? (v ? 1 : 0) : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.length ? v : null);
const pick = (o: Obj, ...keys: string[]) => keys.map((k) => o[k]).find((v) => v !== undefined && v !== null);
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.map((x) => String(x)) : []);
const transcriptId = (s: string) => s.replace(/\.txt$/i, "");

function source(raw: unknown, i: number): EvalSourceN | null {
  if (typeof raw === "string") return { key: raw, transcript: raw.split("#")[0], text: null, via: "passage" };
  if (!isObj(raw)) return null;
  const key = str(raw.key) ?? str(raw.chunk) ?? `source#${i}`;
  return {
    key,
    transcript: str(raw.transcript) ?? (key.includes("#") && !key.startsWith("graph#") ? key.split("#")[0] : null),
    text: str(raw.text),
    via: str(raw.via) ?? "passage",
    gql: str(raw.gql) ?? undefined,
    columns: Array.isArray(raw.columns) ? strings(raw.columns) : undefined,
    rows: Array.isArray(raw.rows) ? (raw.rows.filter(isObj) as Record<string, unknown>[]) : undefined,
  };
}

function graphQuery(raw: unknown): GraphQueryN | null {
  if (typeof raw === "string") return { gql: raw };
  if (!isObj(raw)) return null;
  const gql = str(raw.gql) ?? str(raw.query);
  if (!gql) return null;
  return {
    gql,
    question: str(raw.question) ?? undefined,
    outcome: str(raw.outcome) ?? undefined,
    warning: str(raw.warning) ?? undefined,
    elapsedMs: num(raw.elapsedMs) ?? undefined,
  };
}

export function normalizeResult(raw: unknown): ArmResultN {
  const r = isObj(raw) ? raw : {};
  const premise = r.premiseHandled;
  return {
    answer: str(r.answer) ?? "",
    covered: Array.isArray(r.covered) ? r.covered.map(Boolean) : [],
    recall: num(r.recall),
    precision: num(r.precision),
    extra: Array.isArray(r.extra) ? strings(r.extra) : null,
    premiseHandled: typeof premise === "boolean" ? premise : null,
    evidenceHit: num(r.evidenceHit),
    scopePrecision: num(r.scopePrecision),
    sources: (Array.isArray(r.sources) ? r.sources : []).map(source).filter((s): s is EvalSourceN => !!s),
    graphQueries: (Array.isArray(r.graphQueries) ? r.graphQueries : []).map(graphQuery).filter((g): g is GraphQueryN => !!g),
    latencyMs: num(r.latencyMs),
    retrievalMs: num(r.retrievalMs),
    answerMs: num(r.answerMs),
    groundingTokens: num(r.groundingTokens),
    kbTokens: num(r.kbTokens),
    totalTokens: num(r.totalTokens) ?? (num(r.groundingTokens) !== null || num(r.kbTokens) !== null ? (num(r.groundingTokens) ?? 0) + (num(r.kbTokens) ?? 0) : null),
    correct: typeof r.correct === "boolean" ? r.correct : null,
    judgeNotes: str(r.judgeNotes),
    scope: str(r.scope),
    scopeMs: num(r.scopeMs),
    sameAs: str(r.sameAs),
    error: str(r.error),
  };
}

export function normalizeScope(raw: unknown): ScopeN | null {
  if (!isObj(raw) || !Array.isArray(raw.calls)) return null;
  return {
    calls: strings(raw.calls),
    reason: str(raw.reason),
    ms: num(raw.ms),
    source: str(raw.source),
    expected: Array.isArray(raw.expected) ? strings(raw.expected) : null,
    correct: typeof raw.correct === "boolean" ? raw.correct : null,
  };
}

export function normalizeResults(results: unknown): Record<string, ArmResultN> {
  const out: Record<string, ArmResultN> = {};
  if (isObj(results)) for (const [arm, r] of Object.entries(results)) out[arm] = normalizeResult(r);
  return out;
}

function mean(values: (number | null)[]): number | null {
  const v = values.filter((x): x is number => x !== null);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
}

/** Fully right, as Microsoft counts it: every expected item, no wrong extras on a complete list, a false premise corrected. */
export function isCorrect(q: QuestionN, r: ArmResultN): boolean {
  if (r.correct !== null) return r.correct;
  if (r.error || r.recall !== 1) return false;
  if (q.completeList && (r.extra?.length ?? 0) > 0) return false;
  if (q.wrongPremise && r.premiseHandled === false) return false;
  return true;
}

const inMain = (q: QuestionN) => !q.suite.length || q.suite.includes("main");

export function computeAggregate(questions: QuestionN[], arm: string, suite?: string): AggregateN {
  const cells = questions.filter((q) => q.results[arm] && (!suite || q.suite.includes(suite))).map((q) => [q, q.results[arm]] as const);
  const ok = cells.filter(([, r]) => !r.error);
  const main = ok.filter(([q]) => inMain(q));
  const mainCats = [...new Set(main.map(([q]) => q.kind).filter((k): k is string => !!k))];
  const cats = [...new Set(ok.map(([q]) => q.kind).filter((k): k is string => !!k))];
  const premise = ok.filter(([q]) => q.wrongPremise).map(([, r]) => r.premiseHandled);
  const lists = ok.filter(([q]) => q.completeList).map(([, r]) => r);
  return {
    questions: cells.length,
    errors: cells.length - ok.length,
    mainQuestions: main.length,
    correct: mean(main.map(([q, r]) => (isCorrect(q, r) ? 1 : 0))),
    correctByCategory: Object.fromEntries(mainCats.map((c) => [c, mean(main.filter(([q]) => q.kind === c).map(([q, r]) => (isCorrect(q, r) ? 1 : 0)))])),
    totalTokens: mean(main.map(([, r]) => r.totalTokens)),
    recall: mean(ok.map(([, r]) => r.recall)),
    precision: mean(lists.map((r) => r.precision)),
    listsAnswered: lists.length ? `${lists.filter((r) => r.precision !== null).length}/${lists.length}` : null,
    wrongItems: lists.length ? lists.reduce((n, r) => n + (r.extra?.length ?? 0), 0) : null,
    evidenceHit: mean(ok.map(([, r]) => r.evidenceHit)),
    scopePrecision: mean(ok.map(([, r]) => r.scopePrecision)),
    latencyMs: mean(ok.map(([, r]) => r.latencyMs)),
    groundingTokens: mean(ok.map(([, r]) => r.groundingTokens)),
    kbTokens: mean(ok.map(([, r]) => r.kbTokens)),
    premiseHandled: premise.length ? `${premise.filter(Boolean).length}/${premise.length}` : null,
    graphQueries: ok.reduce((n, [, r]) => n + r.graphQueries.length, 0),
    byCategory: Object.fromEntries(cats.map((c) => [c, mean(ok.filter(([q]) => q.kind === c).map(([, r]) => r.recall))])),
  };
}

function aggregateFrom(raw: unknown, fallback: AggregateN): AggregateN {
  if (!isObj(raw)) return fallback;
  const correctByCat = isObj(raw.correctByCategory)
    ? (Object.fromEntries(Object.entries(raw.correctByCategory).map(([k, v]) => [k, num(v)])) as Record<string, number | null>)
    : fallback.correctByCategory;
  const byCat = isObj(raw.recallByCategory) ? (Object.fromEntries(Object.entries(raw.recallByCategory).map(([k, v]) => [k, num(v)])) as Record<string, number | null>) : fallback.byCategory;
  const value = (...keys: string[]) => {
    const v = num(pick(raw, ...keys));
    return v;
  };
  return {
    questions: value("questions") ?? fallback.questions,
    errors: value("errors") ?? fallback.errors,
    mainQuestions: value("mainQuestions") ?? fallback.mainQuestions,
    correct: value("correct") ?? fallback.correct,
    correctByCategory: correctByCat,
    totalTokens: value("totalTokens", "meanTotalTokens") ?? fallback.totalTokens,
    recall: value("recall", "meanRecall") ?? fallback.recall,
    precision: value("precision", "meanPrecision") ?? fallback.precision,
    listsAnswered: str(raw.listsAnswered) ?? fallback.listsAnswered,
    wrongItems: value("wrongItems") ?? fallback.wrongItems,
    evidenceHit: value("evidenceHit", "meanEvidenceHit") ?? fallback.evidenceHit,
    scopePrecision: value("scopePrecision", "meanScopePrecision") ?? fallback.scopePrecision,
    latencyMs: value("latencyMs", "meanLatencyMs") ?? fallback.latencyMs,
    groundingTokens: value("groundingTokens", "meanGroundingTokens") ?? fallback.groundingTokens,
    kbTokens: value("kbTokens", "meanKbTokens") ?? fallback.kbTokens,
    premiseHandled: str(raw.premiseHandled) ?? fallback.premiseHandled,
    graphQueries: value("graphQueries") ?? fallback.graphQueries,
    byCategory: byCat,
  };
}

export function normalizeEval(raw: unknown): EvalN {
  const d = isObj(raw) ? raw : {};
  const questions: QuestionN[] = (Array.isArray(d.questions) ? d.questions : []).filter(isObj).map((q, i) => ({
    id: str(q.id) ?? `Q${i + 1}`,
    question: str(q.question) ?? "",
    kind: str(pick(q, "kind", "category")),
    expected: strings(pick(q, "expected", "expected_answer")),
    expectedEvidence: strings(pick(q, "expectedEvidence", "expected_evidence")).map(transcriptId),
    expectedScope: Array.isArray(pick(q, "expectedScope", "expected_scope")) ? strings(pick(q, "expectedScope", "expected_scope")) : null,
    completeList: Boolean(pick(q, "completeList", "complete_list")),
    wrongPremise: Boolean(pick(q, "wrongPremise", "wrong_premise")),
    hops: num(q.hops),
    benchmark: str(q.benchmark),
    scoringNote: str(pick(q, "scoringNote", "scoring_note")),
    suite: strings(q.suite),
    period: str(q.period),
    results: normalizeResults(q.results),
  }));

  const declared = (Array.isArray(d.arms) ? d.arms : []).filter(isObj).map((a) => ({
    id: String(a.id),
    label: str(a.label) ?? String(a.id),
    description: str(a.description) ?? undefined,
    group: str(a.group) ?? undefined,
    basis: str(a.basis) ?? undefined,
    docs: str(a.docs) ?? undefined,
    twin: str(a.twin),
  }));
  const seen = new Set(declared.map((a) => a.id));
  const extra = [...new Set(questions.flatMap((q) => Object.keys(q.results)))].filter((id) => !seen.has(id)).map((id) => ({ id, label: id }));
  const arms = [...declared, ...extra];

  const rawAgg = isObj(d.aggregate) ? d.aggregate : {};
  const aggregate = Object.fromEntries(arms.map((a) => [a.id, aggregateFrom(rawAgg[a.id], computeAggregate(questions, a.id))]));

  const scopes: Record<string, ScopeN> = {};
  if (isObj(d.scopeResolution))
    for (const [id, sc] of Object.entries(d.scopeResolution)) {
      const n = normalizeScope(sc);
      if (n) scopes[id] = n;
    }
  const declaredCats = strings(d.categories);
  const usedCats = [...new Set(questions.map((q) => q.kind).filter((k): k is string => !!k))];
  const categories = [...declaredCats.filter((c) => usedCats.includes(c)), ...usedCats.filter((c) => !declaredCats.includes(c))];

  const models = isObj(d.models) ? d.models : {};
  return {
    generatedAt: str(d.generatedAt),
    chatModel: str(models.chat) ?? str(d.model),
    embeddingModel: str(models.embedding),
    arms,
    categories,
    suites: isObj(d.suites) ? (Object.fromEntries(Object.entries(d.suites).map(([k, v]) => [k, strings(v)])) as Record<string, string[]>) : {},
    questions,
    scopes,
    aggregate,
  };
}
