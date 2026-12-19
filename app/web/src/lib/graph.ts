import type { Edge, Entity, GraphSummary, OntologyArtifact } from "../types";
import { isAttributePredicate, isLiteralType, predicateLabel } from "./format";

// An in-memory index over entities.json + edges.json so views can answer
// "who is connected to X, and by what" without re-scanning the lists.

export interface GraphModel {
  entities: Entity[];
  edges: Edge[];
  byId: Map<string, Entity>;
  out: Map<string, Edge[]>;
  inc: Map<string, Edge[]>;
  types: string[];
  predicates: string[];
  /** Attribute values per entity, from entity.attributes and from "prop:" edges to literal nodes. */
  attributes: Map<string, Record<string, string[]>>;
}

function addValues(target: Record<string, string[]>, name: string, values: string[]) {
  const list = (target[name] ??= []);
  for (const v of values) if (!list.some((x) => x.toLowerCase() === v.toLowerCase())) list.push(v);
}

export function buildGraph(entities: Entity[], edges: Edge[]): GraphModel {
  const byId = new Map(entities.map((e) => [e.id, e]));
  const out = new Map<string, Edge[]>();
  const inc = new Map<string, Edge[]>();
  const attributes = new Map<string, Record<string, string[]>>();

  for (const e of entities) {
    const attrs: Record<string, string[]> = {};
    for (const [k, v] of Object.entries(e.attributes ?? {})) addValues(attrs, k, Array.isArray(v) ? v.map(String) : [String(v)]);
    attributes.set(e.id, attrs);
  }

  for (const edge of edges) {
    if (!out.has(edge.source)) out.set(edge.source, []);
    if (!inc.has(edge.target)) inc.set(edge.target, []);
    out.get(edge.source)!.push(edge);
    inc.get(edge.target)!.push(edge);
    const target = byId.get(edge.target);
    if (isAttributePredicate(edge.predicate) && target) {
      const attrs = attributes.get(edge.source) ?? {};
      addValues(attrs, edge.predicate.slice(5), [target.name]);
      attributes.set(edge.source, attrs);
    }
  }

  const types = [...new Set(entities.map((e) => e.type))].sort((a, b) => {
    const la = isLiteralType(a) ? 1 : 0;
    const lb = isLiteralType(b) ? 1 : 0;
    return la - lb || a.localeCompare(b);
  });
  const predicates = [...new Set(edges.map((e) => e.predicate))].sort();

  return { entities, edges, byId, out, inc, types, predicates, attributes };
}

/** Group a list of edges by predicate, largest groups first. */
export function groupByPredicate(edges: Edge[]): [string, Edge[]][] {
  const groups = new Map<string, Edge[]>();
  for (const e of edges) {
    if (!groups.has(e.predicate)) groups.set(e.predicate, []);
    groups.get(e.predicate)!.push(e);
  }
  for (const list of groups.values()) list.sort((a, b) => b.count - a.count);
  return [...groups.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
}

/** Smallest min-degree threshold that leaves at most `limit` nodes visible. */
export function defaultMinDegree(entities: Entity[], limit = 150): number {
  const degrees = entities.map((e) => e.degree).sort((a, b) => b - a);
  if (degrees.length <= limit) return 1;
  return Math.max(1, degrees[limit] + 1);
}

export interface PredicateCoverage {
  /** Extraction counts keyed by ontology name ("prop:jobTitle" is folded into "jobTitle"). */
  extracted: Map<string, { triples: number; distinct: number }>;
  unused: string[];
  off: string[];
}

/** Which declared relationships/attributes were extracted, which never were, and what came back off-vocabulary. */
export function predicateCoverage(summary: GraphSummary | null, ontology: OntologyArtifact | null): PredicateCoverage {
  const extracted = new Map<string, { triples: number; distinct: number }>();
  for (const [k, v] of Object.entries(summary?.byPredicate ?? {})) {
    const name = predicateLabel(k);
    const cur = extracted.get(name) ?? { triples: 0, distinct: 0 };
    extracted.set(name, { triples: cur.triples + (v.triples ?? 0), distinct: cur.distinct + (v.distinct ?? 0) });
  }
  const o = ontology?.summary;
  if (!o) {
    const unused = (summary?.unused ?? []).filter((u) => !extracted.has(u));
    const off = (summary?.offOntology ?? []).map(predicateLabel).filter((p) => !unused.includes(p) && !(summary?.unused ?? []).includes(p));
    return { extracted, unused, off };
  }
  const declared = new Set([...(o.relationships ?? []), ...(o.attributes ?? [])].map((r) => r.name));
  return {
    extracted,
    unused: [...declared].filter((d) => !extracted.has(d)).sort(),
    off: [...extracted.keys()].filter((k) => !declared.has(k)).sort(),
  };
}
