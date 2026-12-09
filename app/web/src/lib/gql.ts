// Turns a graph source (the GQL the knowledge base wrote plus the rows it returned) back into the
// entities and relationships those rows stand for, so an answer can show the part of the graph it used.
//
// The parser is deliberately small: it reads the MATCH patterns `(var:Label)-[:rel]->(var2)` (either
// arrow direction), the RETURN items `var.prop AS alias`, and literal names in WHERE (`var.name = '...'`).
// When a row cannot be mapped onto the pattern (UNIONs with literal columns, aggregates only), the
// caller falls back to the rows table.

export interface GqlNode {
  id: string;
  label: string;
  type: string;
  details: string[];
}

export interface GqlEdge {
  id: string;
  source: string;
  target: string;
  rel: string;
}

export interface GqlGraph {
  nodes: GqlNode[];
  edges: GqlEdge[];
  rows: number;
  mappedRows: number;
}

interface Pattern {
  types: Map<string, string>;
  edges: { from: string; to: string; rel: string }[];
  returns: Map<string, { v: string; prop: string } | { literal: string } | { expr: string }>;
  names: Map<string, string>;
}

const NODE = /\(\s*(\w*)\s*(?::\s*`?(\w+)`?)?\s*(?:WHERE[^)]*)?\)/g;
const EDGE = /^\s*(<)?-\s*\[\s*\w*\s*:\s*`?(\w+)`?[^\]]*\]\s*-(>)?\s*$/;

function stripExists(text: string): string {
  // NOT EXISTS { ... } and EXISTS { ... } describe filters, not the rows that came back.
  let out = text;
  for (let i = 0; i < 5 && /EXISTS\s*\{/i.test(out); i++) out = out.replace(/(NOT\s+)?EXISTS\s*\{[^{}]*\}/gi, "TRUE");
  return out;
}

function splitTop(text: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let quote = "";
  let cur = "";
  for (const ch of text) {
    if (quote) {
      if (ch === quote) quote = "";
    } else if (ch === "'" || ch === '"') quote = ch;
    else if ("([{".includes(ch)) depth++;
    else if (")]}".includes(ch)) depth--;
    else if (ch === "," && depth === 0) {
      parts.push(cur.trim());
      cur = "";
      continue;
    }
    cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}

function parsePart(text: string): Pattern {
  const p: Pattern = { types: new Map(), edges: [], returns: new Map(), names: new Map() };
  const retAt = text.search(/\bRETURN\b/i);
  const body = stripExists(retAt >= 0 ? text.slice(0, retAt) : text);

  // Node patterns in order; an edge links two consecutive nodes when only an edge pattern sits between them.
  const nodes = [...body.matchAll(NODE)];
  for (const m of nodes) if (m[1] && m[2] && !p.types.has(m[1])) p.types.set(m[1], m[2]);
  for (let i = 1; i < nodes.length; i++) {
    const a = nodes[i - 1];
    const b = nodes[i];
    const between = body.slice((a.index ?? 0) + a[0].length, b.index);
    const e = EDGE.exec(between);
    if (!e || !a[1] || !b[1]) continue;
    const [from, to] = e[1] && !e[3] ? [b[1], a[1]] : [a[1], b[1]];
    p.edges.push({ from, to, rel: e[2] });
  }
  for (const m of body.matchAll(/\(\s*(\w+)\s*:\s*`?\w+`?\s+WHERE\s+\1\.name\s*=\s*'([^']+)'/gi)) p.names.set(m[1], m[2]);
  for (const m of body.matchAll(/(?:LOWER\(\s*)?\b(\w+)\.name\s*\)?\s*=\s*(?:LOWER\(\s*)?'([^']+)'/gi)) if (!p.names.has(m[1])) p.names.set(m[1], m[2]);

  if (retAt >= 0) {
    const ret = text.slice(retAt).replace(/^RETURN\s+(DISTINCT\s+)?/i, "").split(/\b(?:ORDER\s+BY|GROUP\s+BY|LIMIT|SKIP|OFFSET)\b/i)[0];
    for (const item of splitTop(ret)) {
      const m = /^(.*?)\s+AS\s+`?(\w+)`?$/i.exec(item);
      const expr = (m ? m[1] : item).trim();
      const alias = m ? m[2] : expr;
      const prop = /^(\w+)\.(\w+)$/.exec(expr);
      const lit = /^'([^']*)'$/.exec(expr);
      p.returns.set(alias, prop ? { v: prop[1], prop: prop[2] } : lit ? { literal: lit[1] } : { expr });
    }
  }
  return p;
}

const norm = (s: string) => s.trim().replace(/\s+/g, " ").toUpperCase();
const pretty = (s: string) => (s === s.toUpperCase() ? s.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase()) : s);
const shown = (v: unknown) => (v === null || v === undefined || v === "" ? null : String(v));

export function graphFromRows(gql: string, rows: Record<string, unknown>[]): GqlGraph {
  const parts = gql.split(/\bUNION(?:\s+ALL|\s+DISTINCT)?\b/i).map(parsePart);
  const nodes = new Map<string, GqlNode>();
  const edges = new Map<string, GqlEdge>();
  let mapped = 0;

  for (const row of rows) {
    // In a UNION, the part whose literal RETURN values match this row produced it.
    const part =
      parts.find((p) => [...p.returns.entries()].every(([alias, r]) => !("literal" in r) || shown(row[alias]) === r.literal)) ?? parts[0];
    const ids = new Map<string, string>();
    const vars = new Set([...part.types.keys(), ...[...part.returns.values()].flatMap((r) => ("v" in r ? [r.v] : []))]);
    for (const v of vars) {
      const alias = [...part.returns.entries()].find(([, r]) => "v" in r && r.v === v && r.prop === "name")?.[0];
      const name = (alias ? shown(row[alias]) : null) ?? part.names.get(v) ?? null;
      if (!name) continue;
      const type = part.types.get(v) ?? "Entity";
      const id = `${type}:${norm(name)}`;
      const node = nodes.get(id) ?? { id, label: pretty(name), type, details: [] };
      for (const [a, r] of part.returns) {
        const val = shown(row[a]);
        if (val && "v" in r && r.v === v && r.prop !== "name") {
          const d = `${r.prop}: ${val}`;
          if (!node.details.includes(d)) node.details.push(d);
        }
      }
      nodes.set(id, node);
      ids.set(v, id);
    }
    // Aggregates (count(...) AS calls) belong to the row; hang them on its first entity.
    const first = [...ids.values()][0];
    if (first)
      for (const [a, r] of part.returns) {
        const val = shown(row[a]);
        if (val && "expr" in r && /\(/.test(r.expr)) {
          const d = `${a}: ${val}`;
          const n = nodes.get(first)!;
          if (!n.details.includes(d)) n.details.push(d);
        }
      }
    let linked = false;
    for (const e of part.edges) {
      const s = ids.get(e.from);
      const t = ids.get(e.to);
      if (!s || !t || s === t) continue;
      const id = `${s}|${e.rel}|${t}`;
      edges.set(id, { id, source: s, target: t, rel: e.rel });
      linked = true;
    }
    if (linked || (part.edges.length === 0 && ids.size)) mapped++;
  }
  return { nodes: [...nodes.values()], edges: [...edges.values()], rows: rows.length, mappedRows: mapped };
}
