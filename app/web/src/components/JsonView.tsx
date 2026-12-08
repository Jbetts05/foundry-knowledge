import { useMemo, useState } from "react";
import { CodeBlock } from "./Code";
import { Caret, CopyButton } from "./ui";

// Collapsible JSON tree with a "raw" toggle. Long strings are clipped until clicked, and
// strings that are themselves JSON (e.g. an inline ontology) can be expanded as a tree.

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

const CLIP = 160;

function summarize(value: Json): string {
  if (Array.isArray(value)) return `[${value.length}]`;
  if (value && typeof value === "object") return `{${Object.keys(value).length}}`;
  return "";
}

function tryParse(s: string): Json | undefined {
  const t = s.trim();
  if (!(t.startsWith("{") || t.startsWith("["))) return undefined;
  try {
    return JSON.parse(t) as Json;
  } catch {
    return undefined;
  }
}

function Primitive({ value }: { value: Json }) {
  const [open, setOpen] = useState(false);
  const [asTree, setAsTree] = useState(false);
  if (value === null) return <span className="tok-keyword">null</span>;
  if (typeof value === "boolean") return <span className="tok-keyword">{String(value)}</span>;
  if (typeof value === "number") return <span className="tok-number">{value}</span>;
  const s = String(value);
  const nested = s.length > 40 ? tryParse(s) : undefined;
  if (nested !== undefined && asTree) {
    return (
      <span>
        <button type="button" className="json-more" onClick={() => setAsTree(false)}>
          show as string
        </button>
        <Node value={nested} depth={1} openDepth={1} />
      </span>
    );
  }
  const clipped = !open && s.length > CLIP;
  return (
    <span className="tok-string">
      "{clipped ? s.slice(0, CLIP) : s}
      {clipped && (
        <button type="button" className="json-more" onClick={() => setOpen(true)}>
          … +{s.length - CLIP} chars
        </button>
      )}
      "
      {nested !== undefined && (
        <button type="button" className="json-more" onClick={() => setAsTree(true)}>
          parse as JSON
        </button>
      )}
    </span>
  );
}

function Node({ value, depth, openDepth }: { value: Json; depth: number; openDepth: number }) {
  const [open, setOpen] = useState(depth < openDepth);
  if (value === null || typeof value !== "object") return <Primitive value={value} />;
  const entries: [string, Json][] = Array.isArray(value) ? value.map((v, i) => [String(i), v]) : Object.entries(value);
  if (entries.length === 0) return <span className="json-punct">{Array.isArray(value) ? "[]" : "{}"}</span>;
  return (
    <span className="json-node">
      <button type="button" className="json-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Caret open={open} />
        <span className="json-punct">{summarize(value)}</span>
      </button>
      {open && (
        <ul className="json-children">
          {entries.map(([k, v]) => (
            <li key={k}>
              <span className={Array.isArray(value) ? "json-index" : "tok-key"}>{Array.isArray(value) ? k : `"${k}"`}</span>
              <span className="json-punct">: </span>
              <Node value={v} depth={depth + 1} openDepth={openDepth} />
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

export function JsonView({ data, openDepth = 1, maxHeight = 520 }: { data: unknown; openDepth?: number; maxHeight?: number | string }) {
  const [raw, setRaw] = useState(false);
  const text = useMemo(() => JSON.stringify(data, null, 2) ?? "undefined", [data]);
  return (
    <div className="json-view">
      <div className="json-toolbar">
        <div className="seg" role="group" aria-label="JSON display">
          <button type="button" className={raw ? "" : "on"} aria-pressed={!raw} onClick={() => setRaw(false)}>
            Tree
          </button>
          <button type="button" className={raw ? "on" : ""} aria-pressed={raw} onClick={() => setRaw(true)}>
            Raw
          </button>
        </div>
        <span className="json-size num">{(text.length / 1024).toFixed(1)} KB</span>
        <CopyButton text={text} />
      </div>
      {raw ? (
        <CodeBlock code={text} lang="json" maxHeight={maxHeight} />
      ) : (
        <div className="json-tree" style={{ maxHeight }}>
          <Node value={data as Json} depth={0} openDepth={openDepth} />
        </div>
      )}
    </div>
  );
}
