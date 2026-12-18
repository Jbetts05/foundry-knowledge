// Shapes of the JSON artifacts the lab scripts write. Everything is optional-ish on purpose:
// the explorer must cope with partial builds and with artifacts from older script versions.

export interface RunInfo {
  name: string;
  title: string;
  started: string;
  status: "ok" | "failed" | "incomplete";
  outcome: string;
}

export interface Manifest {
  artifacts: string[];
  logs: string[];
  scripts: string[];
  docs: string[];
  live: boolean;
  corpus: { chunks: number; transcripts: string[] };
  runs: Record<string, RunInfo>;
  license: boolean;
}

export interface Entity {
  id: string;
  name: string;
  type: string;
  degree: number;
  mentions: number;
  transcripts: string[];
  aliases: string[];
  attributes: Record<string, string[] | string>;
}

export interface Edge {
  source: string;
  predicate: string;
  target: string;
  count: number;
  transcripts: string[];
  evidence: string[];
}

export interface SplitName {
  type: string;
  names: string[];
  ids: string[];
  degrees: number[];
  similarity: number;
}

export interface GraphSummary {
  graphIndex?: string;
  chunkIndex?: string;
  triples?: number;
  entities?: number;
  relationships?: number;
  attributeValues?: number;
  chunks?: number;
  byType?: Record<string, number>;
  byPredicate?: Record<string, { triples: number; distinct: number }>;
  perTranscript?: Record<string, number>;
  unused?: string[];
  offOntology?: string[];
  mergedNodes?: number;
  splitNames?: SplitName[];
  sampleTriple?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface OntologyClass {
  name: string;
  comment?: string;
}

export interface OntologyRelation {
  name: string;
  domain: string;
  range: string;
  comment?: string;
}

export interface OntologyArtifact {
  version?: string;
  file?: string;
  summary?: {
    classes?: OntologyClass[];
    relationships?: OntologyRelation[];
    attributes?: OntologyRelation[];
    characters?: number;
  };
  purpose?: Record<string, string>;
  document?: unknown;
}

export interface GqlRow {
  row: Record<string, unknown>;
  evidence?: string[];
  evidenceCount?: number | null;
}

export interface GqlDiagnostic {
  code?: string;
  severity?: string;
  phase?: string;
  message?: string;
}

export interface GqlExample {
  title: string;
  lesson?: string;
  gql: string;
  rows?: GqlRow[];
  statistics?: Record<string, unknown>;
  diagnostics?: GqlDiagnostic[];
  error?: string;
}

export interface Topic {
  id: string;
  label: string;
  summary?: string | null;
  level: number;
  parent: string | null;
  memberCount: number;
  keywords: string[];
}

export interface TopicTree {
  generation?: string;
  levels?: number;
  topics: Topic[];
}

export interface EvalArm {
  id: string;
  label: string;
  description?: string;
  group?: string; // "Out of the box" or "Scope first"
  basis?: string; // documented API, preview API, or what this lab adds
  docs?: string;
  twin?: string | null; // the unscoped arm a scope-first arm narrows
}

export interface EvalSource {
  key: string;
  transcript?: string;
  text?: string;
  via?: "passage" | "graph" | "topic" | string;
}

export interface EvalArmResult {
  answer?: string;
  covered?: boolean[];
  recall?: number;
  premiseHandled?: boolean | null;
  evidenceHit?: boolean;
  sources?: EvalSource[];
  graphQueries?: string[];
  latencyMs?: number;
  groundingTokens?: number;
  error?: string | null;
}

export interface EvalQuestion {
  id: string;
  question: string;
  kind?: string;
  benchmark?: string;
  scoringNote?: string;
  expected?: string[];
  expectedEvidence?: string[];
  wrongPremise?: boolean;
  results?: Record<string, EvalArmResult>;
}

export interface EvalAggregate {
  recall?: number;
  evidenceHit?: number;
  latencyMs?: number;
  groundingTokens?: number;
}

export interface EvalResults {
  generatedAt?: string;
  models?: { chat?: string; embedding?: string };
  arms?: EvalArm[];
  questions?: EvalQuestion[];
  aggregate?: Record<string, EvalAggregate>;
}

export interface Chunk {
  key: string;
  transcript: string;
  text: string | null;
}
