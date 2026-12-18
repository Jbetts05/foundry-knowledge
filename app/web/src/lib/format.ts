// Small pure helpers shared by the views: ordering, colours, labels, number formatting.

export const TYPE_COLORS: Record<string, string> = {
  Person: "#0F766E",
  Organization: "#3B5BDB",
  Product: "#C2410C",
  BusinessSegment: "#6B8E23",
  ReportingPeriod: "#0369A1",
  MetricObservation: "#B45309",
  CapacityConstraint: "#BE123C",
  CapacityAction: "#047857",
  AllocationPriority: "#6D28D9",
  literal: "#7C3AED",
};

export const UNKNOWN_COLOR = "#5B6573";

export const isLiteralType = (type: string) => type.startsWith("xsd:") || type === "literal";

export function typeColor(type: string): string {
  if (isLiteralType(type)) return TYPE_COLORS.literal;
  return TYPE_COLORS[type] ?? UNKNOWN_COLOR;
}

export function typeLabel(type: string): string {
  if (isLiteralType(type)) return "Literal value";
  return type.replace(/([a-z])([A-Z])/g, "$1 $2");
}

/** "prop:jobTitle" is how an attribute value shows up in the edge list; strip the prefix for display. */
export const isAttributePredicate = (p: string) => p.startsWith("prop:");
export const predicateLabel = (p: string) => (isAttributePredicate(p) ? p.slice(5) : p);

/** "FY14Q4" -> sortable number 1404. Unknown ids sort last, alphabetically. */
export function transcriptRank(id: string): number {
  const m = /^FY(\d{2})Q(\d)/i.exec(id);
  return m ? Number(m[1]) * 10 + Number(m[2]) : 1e6;
}

export function sortTranscripts(ids: Iterable<string>): string[] {
  return [...new Set(ids)].sort((a, b) => transcriptRank(a) - transcriptRank(b) || a.localeCompare(b));
}

/** Fiscal-year label for an id: "FY14Q4" -> "FY14". */
export const fiscalYear = (id: string) => (/^FY\d{2}/i.exec(id)?.[0] ?? id).toUpperCase();

export function chunkOrder(a: string, b: string): number {
  const [ta, na] = a.split("#");
  const [tb, nb] = b.split("#");
  return transcriptRank(ta) - transcriptRank(tb) || ta.localeCompare(tb) || Number(na) - Number(nb);
}

const intFmt = new Intl.NumberFormat("en-US");

export function fmtInt(n: number | null | undefined): string {
  return typeof n === "number" && Number.isFinite(n) ? intFmt.format(Math.round(n)) : "—";
}

export function fmtPct(n: number | null | undefined, digits = 0): string {
  return typeof n === "number" && Number.isFinite(n) ? `${(n * 100).toFixed(digits)}%` : "—";
}

export function fmtMs(n: number | null | undefined): string {
  if (typeof n !== "number" || !Number.isFinite(n)) return "—";
  return n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)} s` : `${Math.round(n)} ms`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-GB", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

/** Compact "12 May 14:05" for tight table cells; pair with fmtDate in a title. */
export function fmtShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-GB", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export const plural = (n: number, word: string, many = `${word}s`) => `${fmtInt(n)} ${n === 1 ? word : many}`;

/** Last path segment of an OData type: "#Microsoft.Skills.Text.SplitSkill" -> "SplitSkill". */
export const odataShort = (t: string | undefined) => (t ?? "").split(".").pop() ?? "";

// ------------------------------------------------------------------ live graph provenance

function decodeUrlSafeB64(s: string): string {
  const b64 = s.replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(b64);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

/**
 * Mirror of lab/graph.py chunk_key(): the chunk index id looks like
 * "<hash>_<parentB64>_pages_21", where the parent is URL-safe base64 of the blob URL
 * with its '=' padding replaced by a trailing padding-count digit.
 * Returns "FY24Q4#21", or the input unchanged when it does not match.
 */
export function chunkKeyFromId(chunkId: string): string {
  const at = chunkId.lastIndexOf("_pages_");
  if (at < 0) return chunkId;
  const head = chunkId.slice(0, at);
  const number = chunkId.slice(at + "_pages_".length);
  const sep = head.indexOf("_");
  if (sep < 0) return chunkId;
  const parent = head.slice(sep + 1);
  try {
    const pad = Number(parent.slice(-1));
    const url = decodeUrlSafeB64(parent.slice(0, -1) + "=".repeat(Number.isFinite(pad) ? pad : 0));
    const blob = url.split("/").pop() ?? url;
    return `${blob.replace(/\.txt$/i, "")}#${number}`;
  } catch {
    return chunkId;
  }
}

/** Escape a string for use inside a RegExp. */
export const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
