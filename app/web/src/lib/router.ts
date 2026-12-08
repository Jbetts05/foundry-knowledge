import { useEffect, useState } from "react";

// Hash routing keeps deep links working with a plain static file server: #/entities/<id>.

export interface Route {
  view: string;
  parts: string[];
  query: URLSearchParams;
}

function parse(): Route {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [path, search = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean).map((p) => {
    try {
      return decodeURIComponent(p);
    } catch {
      return p;
    }
  });
  return { view: parts[0] ?? "overview", parts: parts.slice(1), query: new URLSearchParams(search) };
}

export function useRoute(): Route {
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const onChange = () => setRoute(parse());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

export function href(view: string, ...parts: (string | number | undefined | null)[]): string {
  const segs = parts.filter((p) => p !== undefined && p !== null && p !== "").map((p) => encodeURIComponent(String(p)));
  return `#/${[view, ...segs].join("/")}`;
}

export function navigate(view: string, ...parts: (string | number | undefined | null)[]) {
  window.location.hash = href(view, ...parts);
}

export const entityHref = (id: string) => href("entities", id);
