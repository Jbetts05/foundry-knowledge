import { createContext, useContext, useEffect, useState } from "react";
import type { Chunk, Manifest } from "../types";

// A resource is loading, loaded, missing (404: the script that writes it has not run yet) or failed.
export type Loadable<T> =
  | { status: "loading" }
  | { status: "ok"; data: T }
  | { status: "missing"; url: string }
  | { status: "error"; error: string };

const pending = new Map<string, Promise<Loadable<unknown>>>();
const settled = new Map<string, Loadable<unknown>>();

async function errorText(res: Response): Promise<string> {
  const body = await res.text();
  try {
    const parsed = JSON.parse(body);
    if (typeof parsed.detail === "string") return `HTTP ${res.status}: ${parsed.detail}`;
  } catch {
    /* not JSON */
  }
  return `HTTP ${res.status}: ${body.slice(0, 300)}`;
}

async function load(url: string, kind: "json" | "text"): Promise<Loadable<unknown>> {
  try {
    const res = await fetch(url);
    if (res.status === 404) return { status: "missing", url };
    if (!res.ok) return { status: "error", error: await errorText(res) };
    const data = kind === "json" ? await res.json() : await res.text();
    return { status: "ok", data };
  } catch (err) {
    return { status: "error", error: String(err) };
  }
}

function request(url: string, kind: "json" | "text"): Promise<Loadable<unknown>> {
  let p = pending.get(url);
  if (!p) {
    p = load(url, kind).then((result) => {
      if (result.status === "error") pending.delete(url); // allow a retry on the next render
      else settled.set(url, result);
      return result;
    });
    pending.set(url, p);
  }
  return p;
}

/** Fetch once per URL and share the result between every component that asks for it. */
export function useResource<T>(url: string | null, kind: "json" | "text" = "json"): Loadable<T> {
  const initial = (url && settled.get(url)) as Loadable<T> | undefined;
  const [state, setState] = useState<{ url: string | null; value: Loadable<T> }>({
    url,
    value: initial ?? { status: "loading" },
  });

  useEffect(() => {
    if (!url) return;
    let alive = true;
    request(url, kind).then((value) => {
      if (alive) setState({ url, value: value as Loadable<T> });
    });
    return () => {
      alive = false;
    };
  }, [url, kind]);

  if (!url) return NOT_REQUESTED;
  if (state.url !== url) return (settled.get(url) as Loadable<T>) ?? { status: "loading" };
  return state.value;
}

// A null URL means "the manifest says this does not exist", so treat it as missing rather than pending.
const NOT_REQUESTED: Loadable<never> = { status: "missing", url: "" };

export const artifactUrl = (path: string) => `/api/artifacts/${path}`;

export function useArtifact<T>(path: string | null): Loadable<T> {
  return useResource<T>(path ? artifactUrl(path) : null, "json");
}

export function useText(url: string | null): Loadable<string> {
  return useResource<string>(url, "text");
}

/** Combine several loadables: ok only when all are ok; missing/error wins over loading. */
export function combine<T extends unknown[]>(...items: { [K in keyof T]: Loadable<T[K]> }): Loadable<T> {
  for (const item of items) if (item.status === "error") return item;
  for (const item of items) if (item.status === "missing") return item;
  for (const item of items) if (item.status === "loading") return item;
  return { status: "ok", data: items.map((i) => (i as { data: unknown }).data) as T };
}

// ------------------------------------------------------------------ chunks

const chunkCache = new Map<string, Chunk>();

export const transcriptOf = (key: string) => key.split("#")[0];

/** Batch-fetch chunk texts by key ("FY24Q4#21"); cached for the whole session. */
export async function fetchChunks(keys: string[]): Promise<Chunk[]> {
  const need = [...new Set(keys.filter((k) => !chunkCache.has(k)))];
  for (let i = 0; i < need.length; i += 500) {
    const res = await fetch("/api/chunks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keys: need.slice(i, i + 500) }),
    });
    if (!res.ok) throw new Error(await errorText(res));
    for (const row of (await res.json()) as Chunk[]) chunkCache.set(row.key, row);
  }
  return keys.map((k) => chunkCache.get(k) ?? { key: k, transcript: transcriptOf(k), text: null });
}

export function useChunks(keys: string[]): Loadable<Chunk[]> {
  const signature = keys.join("|");
  const cached = keys.every((k) => chunkCache.has(k));
  const [state, setState] = useState<{ sig: string; value: Loadable<Chunk[]> }>({
    sig: "",
    value: { status: "loading" },
  });

  useEffect(() => {
    if (cached) return;
    let alive = true;
    fetchChunks(keys)
      .then((rows) => alive && setState({ sig: signature, value: { status: "ok", data: rows } }))
      .catch((err) => alive && setState({ sig: signature, value: { status: "error", error: String(err) } }));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, cached]);

  if (cached) return { status: "ok", data: keys.map((k) => chunkCache.get(k)!) };
  return state.sig === signature ? state.value : { status: "loading" };
}

// ------------------------------------------------------------------ live endpoints

export async function postJson<T>(url: string, body: unknown): Promise<{ ok: true; data: T } | { ok: false; error: string; status: number; body?: string }> {
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const text = await res.text();
    let parsed: unknown = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = null;
    }
    if (!res.ok) {
      const detail = (parsed as { detail?: unknown; body?: string } | null) ?? null;
      const message = typeof detail?.detail === "string" ? detail.detail : text.slice(0, 400) || res.statusText;
      return { ok: false, status: res.status, error: message, body: detail?.body };
    }
    return { ok: true, data: parsed as T };
  } catch (err) {
    return { ok: false, status: 0, error: String(err) };
  }
}

// ------------------------------------------------------------------ manifest

export const ManifestContext = createContext<Loadable<Manifest>>({ status: "loading" });

export function useManifest(): Manifest | null {
  const m = useContext(ManifestContext);
  return m.status === "ok" ? m.data : null;
}

export function useHas(path: string): boolean | null {
  const m = useManifest();
  return m ? m.artifacts.includes(path) : null;
}
