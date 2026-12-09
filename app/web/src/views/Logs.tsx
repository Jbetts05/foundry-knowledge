import { useMemo, useRef, useState } from "react";
import { useManifest, useText } from "../lib/api";
import { fmtDate } from "../lib/format";
import { href } from "../lib/router";
import type { RunInfo } from "../types";
import { CodeBlock } from "../components/Code";
import { Badge, EmptyState, ErrorNote, Loading, PageHead, Panel } from "../components/ui";

function logsFor(script: string, logs: string[]): string[] {
  return logs.filter((l) => l === script || l.startsWith(`${script}_`)).sort();
}

// A script can have several logs (for example a step re-run on its own); the newest says how it ended.
function latestRun(logs: string[], runs: Record<string, RunInfo>): RunInfo | undefined {
  return logs
    .map((l) => runs[l])
    .filter((r): r is RunInfo => !!r)
    .sort((a, b) => b.started.localeCompare(a.started))[0];
}

function StatusBadge({ run }: { run?: RunInfo }) {
  if (!run) return <Badge>not run</Badge>;
  if (run.status === "ok") return <Badge tone="teal">ok</Badge>;
  if (run.status === "failed") return <Badge tone="danger">failed</Badge>;
  return <Badge tone="ochre">incomplete</Badge>;
}

export function Logs({ selected }: { selected: string | null }) {
  const manifest = useManifest();
  if (!manifest) return <Loading />;
  const scripts = [...manifest.scripts].sort();
  const orphanLogs = manifest.logs.filter((l) => !scripts.some((s) => logsFor(s, [l]).length));
  const entries = [...scripts, ...orphanLogs];
  // A deep link may name a script, an orphan log, or one of several logs of a script.
  const owner = selected && !entries.includes(selected) ? scripts.find((s) => logsFor(s, [selected]).length) : undefined;
  const current = owner ?? (selected && entries.includes(selected) ? selected : entries[0]);
  const initialLog = owner ? selected : null;

  return (
    <>
      <PageHead
        title="Run logs"
        lede={
          <>
            Read the code, then read what it did. Every numbered script prints its steps as it runs: lines starting with{" "}
            <code className="inline-code">==</code> open a step, <code className="inline-code">-&gt;</code> lines explain what just
            happened, and <code className="inline-code">&lt;-</code> lines are the HTTP calls it made.
          </>
        }
      />
      {!entries.length ? (
        <EmptyState title="No scripts or run logs were found." script="01_provision" />
      ) : (
        <div className="split split-narrow">
          <nav className="example-list" aria-label="Scripts">
            <ol>
              {entries.map((name) => {
                const logs = scripts.includes(name) ? logsFor(name, manifest.logs) : [name];
                const run = latestRun(logs, manifest.runs);
                return (
                  <li key={name}>
                    <a href={href("logs", name)} className={name === current ? "active" : ""} aria-current={name === current ? "page" : undefined}>
                      <span className="num example-n">{/^\d+/.exec(name)?.[0] ?? "··"}</span>
                      <span className="example-title">
                        {name.replace(/^\d+_/, "").replace(/_/g, " ")}
                        {run?.title && <span className="example-sub">{run.title}</span>}
                      </span>
                      <StatusBadge run={run} />
                    </a>
                  </li>
                );
              })}
            </ol>
          </nav>
          {current && (
            <ScriptAndLog
              key={`${current}/${initialLog ?? ""}`}
              name={current}
              isScript={scripts.includes(current)}
              logs={scripts.includes(current) ? logsFor(current, manifest.logs) : [current]}
              initialLog={initialLog}
              runs={manifest.runs}
            />
          )}
        </div>
      )}
    </>
  );
}

function ScriptAndLog({
  name,
  isScript,
  logs,
  initialLog,
  runs,
}: {
  name: string;
  isScript: boolean;
  logs: string[];
  initialLog: string | null;
  runs: Record<string, RunInfo>;
}) {
  const [logName, setLogName] = useState(initialLog && logs.includes(initialLog) ? initialLog : logs[0]);
  const source = useText(isScript ? `/api/scripts/${encodeURIComponent(name)}` : null);
  const log = useText(logName ? `/api/logs/${encodeURIComponent(logName)}` : null);
  const run = logName ? runs[logName] : undefined;
  const laterOk =
    run?.status === "failed"
      ? logs.find((l) => l !== logName && runs[l]?.status === "ok" && runs[l].started > run.started)
      : undefined;

  return (
    <div className="pair">
      {isScript && (
        <Panel title={<span className="num">scripts/{name}.py</span>} className="pair-pane" flush>
          {source.status === "ok" ? (
            <CodeBlock code={source.data} lang="python" lineNumbers maxHeight="calc(100vh - 220px)" className="pane-code" />
          ) : source.status === "loading" ? (
            <Loading />
          ) : (
            <ErrorNote>The script source could not be loaded.</ErrorNote>
          )}
        </Panel>
      )}
      <Panel
        title={<span className="num">runs/{logName ?? name}.log</span>}
        meta={
          run && (
            <>
              <StatusBadge run={run} /> {run.started && <span className="small muted">{fmtDate(run.started)}</span>}
            </>
          )
        }
        actions={
          logs.length > 1 ? (
            <select className="input input-sm" value={logName} onChange={(e) => setLogName(e.target.value)} aria-label="Choose a run log">
              {logs.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </select>
          ) : undefined
        }
        className="pair-pane"
        flush
      >
        {!logs.length ? (
          <EmptyState title="This script has not been run yet, so there is no log." script={name} />
        ) : log.status === "ok" ? (
          <>
            {laterOk && (
              <div className="notice log-later">
                This run stopped with an error.{" "}
                <button type="button" className="link-btn" onClick={() => setLogName(laterOk)}>
                  runs/{laterOk}.log
                </button>{" "}
                is a later run of the same script that finished OK.
              </div>
            )}
            <LogText text={log.data} outcome={run?.outcome} />
          </>
        ) : log.status === "loading" ? (
          <Loading />
        ) : (
          <ErrorNote>The run log could not be loaded.</ErrorNote>
        )}
      </Panel>
    </div>
  );
}

type LineKind = "step" | "note" | "http" | "meta" | "ok" | "error" | "plain";

function classify(line: string): LineKind {
  const t = line.trimStart();
  if (t.startsWith("== ")) return "step";
  if (/^# finished OK/i.test(t)) return "ok";
  if (/^# FAILED|^Traceback|^\w*Error:|^\s*raise /.test(t)) return "error";
  if (t.startsWith("# ")) return "meta";
  if (t.startsWith("-> ")) return "note";
  if (t.startsWith("<- ") || /^(GET|POST|PUT|PATCH|DELETE) https?:/.test(t)) return "http";
  return "plain";
}

function LogText({ text, outcome }: { text: string; outcome?: string }) {
  const host = useRef<HTMLDivElement>(null);
  const lines = useMemo(() => text.replace(/\r\n/g, "\n").split("\n").map((l) => ({ l, k: classify(l) })), [text]);
  const steps = lines.map((x, i) => ({ ...x, i })).filter((x) => x.k === "step");
  const jump = (i: number) => {
    const el = host.current?.querySelector<HTMLElement>(`[data-line="${i}"]`);
    if (el && host.current) host.current.scrollTo({ top: el.offsetTop - 8, behavior: "smooth" });
  };
  return (
    <div className="log-wrap">
      {steps.length > 1 && (
        <div className="log-steps" role="navigation" aria-label="Steps in this run">
          {steps.map((s, n) => (
            <button key={s.i} type="button" onClick={() => jump(s.i)} title={s.l.trim().slice(3)}>
              <span className="num">{n + 1}</span> {s.l.trim().slice(3)}
            </button>
          ))}
        </div>
      )}
      {outcome && <p className="log-outcome small">{outcome}</p>}
      <div className="log" ref={host} tabIndex={0} aria-label="Run log">
        {lines.map(({ l, k }, i) => {
          const body = l.trimStart();
          const indent = l.length - body.length;
          return (
            // Indent with padding instead of spaces so wrapped lines hang under their first character.
            <div key={i} data-line={i} className={`log-line log-${k}`} style={indent && k !== "step" ? { paddingLeft: `${indent}ch` } : undefined}>
              {k === "step" ? body.slice(3) : body || "\u00a0"}
            </div>
          );
        })}
      </div>
    </div>
  );
}
