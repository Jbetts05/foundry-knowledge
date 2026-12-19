import type { Topic, TopicTree } from "../types";

// The topic graph can arrive in two shapes:
//  - topics/tree.json  {generation, levels, topics:[{id,label,summary,level,parent,memberCount,keywords}]}
//  - topics/sitemap.json {nodes:[{id,label,level,children,member_count,...}]} straight from the plugin.
// Members may be plain chunk keys or {chunk, rank, score} objects. Normalise both.

export interface TopicModel {
  source: "tree" | "sitemap";
  generation?: string;
  levels: number;
  topics: Topic[];
  byId: Map<string, Topic>;
  children: Map<string, Topic[]>;
  roots: Topic[];
  depth: Map<string, number>;
  /** Member chunk keys per topic, including all descendants for non-leaf topics. */
  members: (id: string) => string[];
  hasMembers: boolean;
}

type RawMembers = Record<string, (string | { chunk?: string; key?: string })[]>;

interface SitemapNode {
  id: string;
  label?: string | null;
  title?: string | null;
  summary?: string | null;
  description?: string | null;
  level?: number;
  children?: (string | { id: string })[];
  member_count?: number;
  memberCount?: number;
  keywords?: string[];
}

function fromSitemap(raw: { nodes?: SitemapNode[]; generation?: string }): { topics: Topic[]; generation?: string } {
  const nodes = raw.nodes ?? [];
  const parentOf = new Map<string, string>();
  for (const n of nodes) for (const c of n.children ?? []) parentOf.set(typeof c === "string" ? c : c.id, n.id);
  const topics = nodes.map<Topic>((n) => ({
    id: n.id,
    label: n.label || n.title || n.id,
    summary: n.summary ?? n.description ?? null,
    level: n.level ?? 0,
    parent: parentOf.get(n.id) ?? null,
    memberCount: n.memberCount ?? n.member_count ?? 0,
    keywords: n.keywords ?? [],
  }));
  return { topics, generation: raw.generation };
}

export function buildTopics(tree: TopicTree | null, sitemap: unknown, rawMembers: RawMembers | null): TopicModel | null {
  let topics: Topic[];
  let generation: string | undefined;
  let source: TopicModel["source"];
  if (tree?.topics?.length) {
    topics = tree.topics.map((t) => ({ ...t, keywords: t.keywords ?? [], memberCount: t.memberCount ?? 0, parent: t.parent ?? null }));
    generation = tree.generation;
    source = "tree";
  } else if (sitemap && typeof sitemap === "object" && Array.isArray((sitemap as { nodes?: unknown }).nodes)) {
    ({ topics, generation } = fromSitemap(sitemap as { nodes: SitemapNode[] }));
    source = "sitemap";
  } else {
    return null;
  }

  const byId = new Map(topics.map((t) => [t.id, t]));
  const children = new Map<string, Topic[]>();
  const roots: Topic[] = [];
  for (const t of topics) {
    if (t.parent && byId.has(t.parent)) {
      if (!children.has(t.parent)) children.set(t.parent, []);
      children.get(t.parent)!.push(t);
    } else roots.push(t);
  }
  const bySize = (a: Topic, b: Topic) => b.memberCount - a.memberCount || a.label.localeCompare(b.label);
  roots.sort(bySize);
  for (const list of children.values()) list.sort(bySize);

  const depth = new Map<string, number>();
  const walk = (t: Topic, d: number) => {
    if (depth.has(t.id)) return; // guard against cycles in malformed data
    depth.set(t.id, d);
    for (const c of children.get(t.id) ?? []) walk(c, d + 1);
  };
  roots.forEach((r) => walk(r, 0));
  const levels = Math.max(0, ...depth.values()) + 1;

  const direct = new Map<string, string[]>();
  for (const [id, list] of Object.entries(rawMembers ?? {})) {
    direct.set(
      id,
      list.map((m) => (typeof m === "string" ? m : m.chunk ?? m.key ?? "")).filter(Boolean),
    );
  }
  const memo = new Map<string, string[]>();
  const members = (id: string): string[] => {
    const hit = memo.get(id);
    if (hit) return hit;
    memo.set(id, []); // cycle guard
    const own = direct.get(id) ?? [];
    const kids = (children.get(id) ?? []).flatMap((c) => members(c.id));
    const all = kids.length ? [...new Set([...own, ...kids])] : own;
    memo.set(id, all);
    return all;
  };

  return {
    source,
    generation,
    levels: tree?.levels ?? levels,
    topics,
    byId,
    children,
    roots,
    depth,
    members,
    hasMembers: direct.size > 0,
  };
}
