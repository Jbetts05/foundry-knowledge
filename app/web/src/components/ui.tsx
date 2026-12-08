import { useState, type CSSProperties, type ReactNode } from "react";
import type { Loadable } from "../lib/api";
import { typeColor, typeLabel } from "../lib/format";

export function PageHead({ title, lede, children }: { title: string; lede?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {lede && <p className="lede">{lede}</p>}
      </div>
      {children && <div className="page-head-aside">{children}</div>}
    </header>
  );
}

export function Panel({
  title,
  meta,
  actions,
  children,
  className = "",
  flush = false,
}: {
  title?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
}) {
  return (
    <section className={`panel ${className}`}>
      {(title || actions || meta) && (
        <div className="panel-head">
          {title && <h2 className="label">{title}</h2>}
          {meta && <span className="panel-meta">{meta}</span>}
          {actions && <div className="panel-actions">{actions}</div>}
        </div>
      )}
      <div className={flush ? "panel-body flush" : "panel-body"}>{children}</div>
    </section>
  );
}

export function TypeDot({ type }: { type: string }) {
  return <span className="type-dot" style={{ background: typeColor(type) }} aria-hidden />;
}

export function TypeChip({ type, count }: { type: string; count?: number }) {
  return (
    <span className="type-chip" style={{ "--c": typeColor(type) } as CSSProperties}>
      <TypeDot type={type} />
      {typeLabel(type)}
      {count !== undefined && <span className="num">{count}</span>}
    </span>
  );
}

export function Badge({ tone = "neutral", children, title }: { tone?: "neutral" | "teal" | "ochre" | "danger" | "violet"; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Code({ children }: { children: ReactNode }) {
  return <code className="inline-code">{children}</code>;
}

export function EmptyState({ title, script, children }: { title: string; script?: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <svg className="empty-mark" viewBox="0 0 48 48" aria-hidden>
        <circle cx="12" cy="14" r="4" />
        <circle cx="36" cy="12" r="3" />
        <circle cx="26" cy="34" r="5" />
        <path d="M15.5 16l7.5 14.5M33.5 14.5L28 29.5M16 14h17" />
      </svg>
      <div>
        <p className="empty-title">{title}</p>
        {script && (
          <p className="empty-hint">
            Run <code className="inline-code">python scripts/{script}.py</code> to produce it, then reload this page.
          </p>
        )}
        {children && <div className="empty-hint">{children}</div>}
      </div>
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <div className="error-note" role="alert">
      {children}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="loading" aria-busy="true">
      <span className="spinner" aria-hidden />
      {label}…
    </div>
  );
}

/** Render a Loadable: a spinner while loading, an empty state naming the producing script when missing. */
export function Load<T>({
  value,
  what,
  script,
  children,
}: {
  value: Loadable<T>;
  what: string;
  script?: string;
  children: (data: T) => ReactNode;
}) {
  if (value.status === "loading") return <Loading />;
  if (value.status === "missing") return <EmptyState title={`${what} has not been generated yet.`} script={script} />;
  if (value.status === "error") return <ErrorNote>Could not load {what}: {value.error}</ErrorNote>;
  return <>{children(value.data)}</>;
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
}: {
  tabs: { id: T; label: ReactNode; disabled?: boolean }[];
  value: T;
  onChange: (id: T) => void;
  label: string;
}) {
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {tabs.map((t) => (
        <button
          key={t.id}
          role="tab"
          type="button"
          aria-selected={t.id === value}
          disabled={t.disabled}
          className={t.id === value ? "tab active" : "tab"}
          onClick={() => onChange(t.id)}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** A thin horizontal bar for inline comparisons; value is 0..1 of the track. */
export function Bar({ value, color = "var(--teal)", title }: { value: number; color?: string; title?: string }) {
  const pct = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0)) * 100;
  return (
    <span className="bar" title={title}>
      <span className="bar-fill" style={{ width: `${pct}%`, background: color }} />
    </span>
  );
}

export function Stat({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return (
    <div className="stat">
      <span className="stat-value num">{value}</span>
      <span className="stat-label">{label}</span>
      {note && <span className="stat-note">{note}</span>}
    </div>
  );
}

export function Disclosure({ summary, children, defaultOpen = false }: { summary: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={open ? "disclosure open" : "disclosure"}>
      <button type="button" className="disclosure-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Caret open={open} />
        {summary}
      </button>
      {open && <div className="disclosure-body">{children}</div>}
    </div>
  );
}

export function Caret({ open }: { open: boolean }) {
  return (
    <svg className={open ? "caret open" : "caret"} viewBox="0 0 12 12" aria-hidden>
      <path d="M4 2.5L7.5 6 4 9.5" />
    </svg>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn btn-ghost btn-sm"
      onClick={() => {
        navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1400);
        });
      }}
    >
      {done ? "Copied" : label}
    </button>
  );
}
