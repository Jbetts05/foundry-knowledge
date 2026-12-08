import { useEffect, useMemo, useRef, useState } from "react";
import { useChunks } from "../lib/api";
import { escapeRegExp } from "../lib/format";

// Evidence = the chunk keys a triple or query row was extracted from. These components turn
// a key like "FY15Q1#12" into the actual transcript passage, with the relevant names marked.

export function HighlightedText({ text, terms }: { text: string; terms: string[] }) {
  const parts = useMemo(() => {
    const clean = [...new Set(terms.map((t) => t.trim()).filter((t) => t.length > 1))].sort((a, b) => b.length - a.length);
    if (!clean.length) return [text];
    const re = new RegExp(`(${clean.map(escapeRegExp).join("|")})`, "gi");
    return text.split(re);
  }, [text, terms]);
  return (
    <>
      {parts.map((p, i) => (i % 2 === 1 ? <mark key={i}>{p}</mark> : p))}
    </>
  );
}

export function ChunkCard({
  chunkKey,
  terms = [],
  text,
  onClose,
}: {
  chunkKey: string;
  terms?: string[];
  text?: string | null;
  onClose?: () => void;
}) {
  const fetched = useChunks(text == null ? [chunkKey] : []);
  const body = useRef<HTMLDivElement>(null);
  const resolved =
    text != null ? text : fetched.status === "ok" ? fetched.data.find((c) => c.key === chunkKey)?.text ?? null : undefined;

  useEffect(() => {
    const mark = body.current?.querySelector("mark");
    if (mark && body.current) body.current.scrollTop = Math.max(0, (mark as HTMLElement).offsetTop - 48);
  }, [resolved]);

  const [transcript, ordinal] = chunkKey.split("#");
  return (
    <div className="chunk-card">
      <div className="chunk-head">
        <span className="num chunk-key">{transcript}</span>
        {ordinal !== undefined && <span className="chunk-ord num">chunk {ordinal}</span>}
        {onClose && (
          <button type="button" className="btn btn-ghost btn-sm chunk-close" onClick={onClose} aria-label={`Close ${chunkKey}`}>
            Close
          </button>
        )}
      </div>
      <div className="chunk-body" ref={body}>
        {resolved === undefined && fetched.status === "error" && <span className="muted">Could not load chunk: {fetched.error}</span>}
        {resolved === undefined && fetched.status !== "error" && <span className="muted">Loading passage…</span>}
        {resolved === null && (
          <span className="muted">
            This chunk is not in <code className="inline-code">artifacts/chunks.json</code> (it is only exported for transcripts
            the graph build covered).
          </span>
        )}
        {typeof resolved === "string" && <HighlightedText text={resolved} terms={terms} />}
      </div>
    </div>
  );
}

export function EvidenceChips({
  keys,
  terms = [],
  total,
  compact = false,
}: {
  keys: string[];
  terms?: string[];
  total?: number | null;
  compact?: boolean;
}) {
  const [open, setOpen] = useState<string[]>([]);
  const toggle = (k: string) => setOpen((cur) => (cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k]));
  const extra = typeof total === "number" && total > keys.length ? total - keys.length : 0;
  if (!keys.length) return <span className="muted small">no evidence recorded</span>;
  return (
    <div className={compact ? "evidence compact" : "evidence"}>
      <div className="evidence-chips">
        {keys.map((k) => (
          <button
            key={k}
            type="button"
            className={open.includes(k) ? "ev-chip on" : "ev-chip"}
            aria-expanded={open.includes(k)}
            onClick={() => toggle(k)}
            title="Show the passage this was extracted from"
          >
            {k}
          </button>
        ))}
        {extra > 0 && (
          <span className="ev-more" title="The graph reported more supporting chunks than were saved in the artifact">
            +{extra} more
          </span>
        )}
      </div>
      {open.map((k) => (
        <ChunkCard key={k} chunkKey={k} terms={terms} onClose={() => toggle(k)} />
      ))}
    </div>
  );
}
