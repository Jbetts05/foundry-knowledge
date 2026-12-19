import { useMemo } from "react";
import type { Edge, Entity, GraphSummary } from "../types";
import { combine, useArtifact, type Loadable } from "./api";
import { buildGraph, type GraphModel } from "./graph";

/** entities.json + edges.json, indexed once and shared by the views that need adjacency. */
export function useGraph(): Loadable<GraphModel> {
  const entities = useArtifact<Entity[]>("graph/entities.json");
  const edges = useArtifact<Edge[]>("graph/edges.json");
  const both = combine<[Entity[], Edge[]]>(entities, edges);
  const ents = both.status === "ok" ? both.data[0] : null;
  const eds = both.status === "ok" ? both.data[1] : null;
  const model = useMemo(() => (ents && eds ? buildGraph(ents, eds) : null), [ents, eds]);
  if (both.status !== "ok") return both;
  return { status: "ok", data: model! };
}

export function useSummary(): Loadable<GraphSummary> {
  return useArtifact<GraphSummary>("graph/summary.json");
}
