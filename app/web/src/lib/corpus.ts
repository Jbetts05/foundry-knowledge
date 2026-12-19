import { useMemo } from "react";
import type { GraphSummary } from "../types";
import { useArtifact, useManifest, useText } from "./api";
import { sortTranscripts } from "./format";

/**
 * The full list of transcripts in the corpus. The fetch log (scripts/02) lists every file it
 * verified; chunks.json and the graph summary only cover what has been processed so far.
 */
export function useCorpus(): { all: string[]; processed: string[]; total: number | null } {
  const manifest = useManifest();
  const hasLog = manifest?.logs.includes("02_fetch_corpus") ?? false;
  const log = useText(hasLog ? "/api/logs/02_fetch_corpus" : null);
  const summary = useArtifact<GraphSummary>(manifest?.artifacts.includes("graph/summary.json") ? "graph/summary.json" : null);

  return useMemo(() => {
    const fromLog: string[] = [];
    let total: number | null = null;
    if (log.status === "ok") {
      total = Number(/^== Transcripts \((\d+)\)/m.exec(log.data)?.[1] ?? NaN) || null;
      for (const m of log.data.matchAll(/^\s+(FY\d{2}Q\d)\s/gm)) fromLog.push(m[1]);
    }
    const processed = sortTranscripts([
      ...(manifest?.corpus.transcripts ?? []),
      ...Object.keys(summary.status === "ok" ? summary.data.perTranscript ?? {} : {}),
    ]);
    const all = sortTranscripts([...fromLog, ...processed]);
    return { all, processed, total: total ?? (all.length || null) };
  }, [log, summary, manifest]);
}
