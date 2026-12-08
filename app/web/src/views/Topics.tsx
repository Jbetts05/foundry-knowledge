import { useMemo, useState } from "react";
import { useArtifact, useChunks, useManifest, transcriptOf } from "../lib/api";
import { useCorpus } from "../lib/corpus";
import { fiscalYear, fmtInt, sortTranscripts, chunkOrder } from "../lib/format";
import { href } from "../lib/router";
import { buildTopics, type TopicModel } from "../lib/topics";
import type { Topic, TopicTree } from "../types";
import { HighlightedText } from "../components/Evidence";
import { JsonView } from "../components/JsonView";
import { Badge, Caret, Disclosure, EmptyState, Loading, PageHead, Panel, Stat } from "../components/ui";

const RAW = [
  { path: "topics/plan.json", label: "plan.json", note: "What the plugin was asked to build: levels, topics per level, model." },
  { path: "topics/verify.json", label: "verify.json", note: "The checks run after the build." },
  { path: "topics/status.json", label: "status.json", note: "Generation status and per-level topic counts." },
  { path: "topics/retrieval.json", label: "retrieval.json", note: "A sample retrieval routed through the topic graph." },
  { path: "topics/sitemap.json", label: "sitemap.json", note: "The raw topic tree as the plugin returns it." },
];

const LEDE = (
  <>
    The entity graph answers &ldquo;who and what&rdquo;. The topic graph answers &ldquo;what was this collection about&rdquo;:
    passages are clustered bottom-up by meaning and each cluster gets a model-written label, then clusters are clustered
    again into broader themes. Each topic keeps its member chunks, so a theme can be traced back to the exact passages.
  </>
);

export function Topics({ selected }: { selected: string | null }) {
  const manifest = useManifest();
  const has = (p: string) => manifest?.artifacts.includes(p) ?? false;
  const tree = useArtifact<TopicTree>(has("topics/tree.json") ? "topics/tree.json" : null);
  const sitemap = useArtifact<unknown>(!has("topics/tree.json") && has("topics/sitemap.json") ? "topics/sitemap.json" : null);
  const members = useArtifact<Record<string, (string | { chunk?: string })[]>>(has("topics/members.json") ? "topics/members.json" : null);

  const loading = !manifest || [tree, sitemap, members].some((l) => l.status === "loading");
  const model = useMemo(
    () =>
      buildTopics(
        tree.status === "ok" ? tree.data : null,
        sitemap.status === "ok" ? sitemap.data : null,
        members.status === "ok" ? members.data : null,
      ),
    [tree, sitemap, members],
  );
  const raws = RAW.filter((r) => has(r.path));

  return (
    <>
      <PageHead title="Topics" lede={LEDE} />
      {loading ? (
        <Loading />
      ) : model && model.topics.length ? (
        <TopicsBody model={model} selected={selected} />
      ) : (
        <EmptyState title="The topic graph has not been built yet." script="07_topics">
          Step 07 builds a topic hierarchy over the same chunk index and exports it to <code className="inline-code">artifacts/topics/</code>.
        </EmptyState>
      )}
      {raws.length > 0 && (
        <Panel title="How it was built" meta="raw outputs saved by step 07">
          <div className="raw-list">
            {raws.map((r) => (
              <RawFile key={r.path} path={r.path} label={r.label} note={r.note} />
            ))}
          </div>
        </Panel>
      )}
    </>
  );
}

function RawFile({ path, label, note }: { path: string; label: string; note: string }) {
  return (
    <Disclosure
      summary={
        <>
          <span className="num">{label}</span>
          <span className="muted small"> {note}</span>
        </>
      }
    >
      <RawFileBody path={path} />
    </Disclosure>
  );
}

// Mounted only while the disclosure is open, so each file is fetched on first open.
function RawFileBody({ path }: { path: string }) {
  const data = useArtifact<unknown>(path);
  if (data.status === "ok") return <JsonView data={data.data} openDepth={2} maxHeight={420} />;
  if (data.status === "error") return <p className="small muted">{data.error}</p>;
  return <Loading />;
}

function TopicsBody({ model, selected }: { model: TopicModel; selected: string | null }) {
  const topic = (selected && model.byId.get(selected)) || null;
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const open = new Set(model.roots.map((r) => r.id));
    // Open the path to a deep-linked topic.
    let cur = topic;
    while (cur?.parent) {
      open.add(cur.parent);
      cur = model.byId.get(cur.parent) ?? null;
    }
    return open;
  });
  const toggle = (id: string) =>
    setExpanded((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const leaves = model.topics.filter((t) => !model.children.has(t.id)).length;
  const maxCount = Math.max(1, ...model.topics.map((t) => t.memberCount));

  return (
    <>
      <div className="stat-row">
        <Stat label="topics" value={fmtInt(model.topics.length)} />
        <Stat label="levels" value={fmtInt(model.levels)} />
        <Stat label="leaf topics" value={fmtInt(leaves)} />
        <Stat label="top-level themes" value={fmtInt(model.roots.length)} />
        {model.generation && <Stat label="generation" value={<span className="num">{model.generation}</span>} />}
      </div>
      <div className="split split-tree">
        <nav className="topic-tree" aria-label="Topic hierarchy">
          <ul role="tree">
            {model.roots.map((t) => (
              <TreeNode key={t.id} t={t} model={model} selected={topic?.id ?? null} expanded={expanded} toggle={toggle} maxCount={maxCount} />
            ))}
          </ul>
        </nav>
        <div className="split-side wide">
          {topic ? (
            <TopicDetail key={topic.id} t={topic} model={model} />
          ) : (
            <Panel title="Reading the tree">
              <p className="small">
                Top-level themes are the broadest clusters; open one to see the narrower topics inside it. The bar next to
                each topic shows how many chunks it holds. Select a topic to read its summary, see which calls it draws
                from, and read the member passages.
              </p>
              {!model.hasMembers && <p className="small muted">Member lists (topics/members.json) were not exported, so passages cannot be shown.</p>}
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}

function TreeNode({
  t,
  model,
  selected,
  expanded,
  toggle,
  maxCount,
}: {
  t: Topic;
  model: TopicModel;
  selected: string | null;
  expanded: Set<string>;
  toggle: (id: string) => void;
  maxCount: number;
}) {
  const kids = model.children.get(t.id) ?? [];
  const open = expanded.has(t.id);
  return (
    <li role="treeitem" aria-expanded={kids.length ? open : undefined} aria-selected={selected === t.id}>
      <div className={selected === t.id ? "tree-row selected" : "tree-row"}>
        {kids.length ? (
          <button type="button" className="tree-toggle" onClick={() => toggle(t.id)} aria-label={open ? "Collapse" : "Expand"}>
            <Caret open={open} />
          </button>
        ) : (
          <span className="tree-toggle leaf" aria-hidden />
        )}
        <a href={href("topics", t.id)} className="tree-label">
          {t.label}
        </a>
        <span className="tree-count num">{fmtInt(t.memberCount)}</span>
        <span className="tree-bar" aria-hidden>
          <span style={{ width: `${(t.memberCount / maxCount) * 100}%` }} />
        </span>
      </div>
      {kids.length > 0 && open && (
        <ul role="group">
          {kids.map((c) => (
            <TreeNode key={c.id} t={c} model={model} selected={selected} expanded={expanded} toggle={toggle} maxCount={maxCount} />
          ))}
        </ul>
      )}
    </li>
  );
}

const PAGE = 20;

function TopicDetail({ t, model }: { t: Topic; model: TopicModel }) {
  const corpus = useCorpus();
  const members = useMemo(() => [...model.members(t.id)].sort(chunkOrder), [model, t.id]);
  const [page, setPage] = useState(0);
  const pageKeys = useMemo(() => members.slice(page * PAGE, page * PAGE + PAGE), [members, page]);
  const chunks = useChunks(pageKeys);
  const kids = model.children.get(t.id) ?? [];
  const path: Topic[] = [];
  for (let cur: Topic | undefined = t; cur; cur = cur.parent ? model.byId.get(cur.parent) : undefined) path.unshift(cur);

  const dist = useMemo(() => {
    const counts = new Map<string, number>();
    for (const k of members) counts.set(transcriptOf(k), (counts.get(transcriptOf(k)) ?? 0) + 1);
    const all = sortTranscripts(new Set([...corpus.all, ...counts.keys()]));
    return { all, counts, max: Math.max(1, ...counts.values()) };
  }, [members, corpus.all]);
  const pages = Math.ceil(members.length / PAGE);

  return (
    <div className="detail">
      <div className="detail-head">
        <nav className="crumbs small" aria-label="Topic path">
          {path.map((p, i) => (
            <span key={p.id}>
              {i > 0 && <span className="muted"> / </span>}
              {p.id === t.id ? <span>{p.label}</span> : <a href={href("topics", p.id)}>{p.label}</a>}
            </span>
          ))}
        </nav>
        <h2>{t.label}</h2>
        <div className="detail-stats">
          <span>
            level <span className="num">{model.depth.get(t.id) ?? t.level}</span>
          </span>
          <span>
            <span className="num">{fmtInt(t.memberCount)}</span> chunks
          </span>
          <span>
            <span className="num">{fmtInt(dist.counts.size)}</span> calls
          </span>
          <span className="num muted">{t.id}</span>
        </div>
      </div>

      {t.summary && <p className="topic-summary">{t.summary}</p>}
      {t.keywords.length > 0 && (
        <div className="chip-row">
          {t.keywords.map((k) => (
            <Badge key={k}>{k}</Badge>
          ))}
        </div>
      )}

      {members.length > 0 && (
        <section className="detail-sec">
          <h3 className="label">Where it comes up</h3>
          <div className="dist" role="img" aria-label={`Member chunks across ${dist.counts.size} calls`}>
            {dist.all.map((tr, i) => {
              const n = dist.counts.get(tr) ?? 0;
              const year = i === 0 || fiscalYear(dist.all[i - 1]) !== fiscalYear(tr);
              return (
                <span key={tr} className={year ? "dist-col year" : "dist-col"} title={`${tr}: ${n} chunks`}>
                  <span className="dist-bar" style={{ height: `${n ? Math.max(6, (n / dist.max) * 100) : 0}%` }} />
                </span>
              );
            })}
          </div>
          <div className="timeline-axis small muted">
            <span className="num">{dist.all[0]}</span>
            <span className="num">{dist.all[dist.all.length - 1]}</span>
          </div>
        </section>
      )}

      {kids.length > 0 && (
        <section className="detail-sec">
          <h3 className="label">Narrower topics</h3>
          <ul className="plain-list">
            {kids.map((k) => (
              <li key={k.id}>
                <a href={href("topics", k.id)}>{k.label}</a> <span className="num muted small">{fmtInt(k.memberCount)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="detail-sec">
        <h3 className="label">
          Member passages {members.length > 0 && <span className="num muted">{fmtInt(members.length)}</span>}
        </h3>
        {!members.length ? (
          <p className="muted small">No member chunks were exported for this topic.</p>
        ) : chunks.status === "loading" ? (
          <Loading />
        ) : (
          <ol className="members" start={page * PAGE + 1}>
            {(chunks.status === "ok" ? chunks.data : []).map((c) => (
              <li key={c.key} className="member">
                <div className="member-head">
                  <span className="num">{c.key}</span>
                </div>
                {c.text ? (
                  <div className="member-text">
                    <HighlightedText text={c.text} terms={t.keywords} />
                  </div>
                ) : (
                  <p className="muted small">This chunk is not in chunks.json (it may come from a transcript outside the export).</p>
                )}
              </li>
            ))}
          </ol>
        )}
        {pages > 1 && (
          <div className="pager">
            <button type="button" className="btn btn-sm" disabled={page === 0} onClick={() => setPage(page - 1)}>
              Previous
            </button>
            <span className="small muted">
              page <span className="num">{page + 1}</span> of <span className="num">{pages}</span>
            </span>
            <button type="button" className="btn btn-sm" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>
              Next
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
