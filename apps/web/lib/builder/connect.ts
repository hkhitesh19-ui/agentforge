import { workflowEdgeSchema, type GraphIssueCode } from "@agentforge/shared-schema";

import { nextEdgeId } from "./defaults";
import type { BuilderGraph } from "./types";

export type BuilderIssueCode =
  | GraphIssueCode
  | "DUPLICATE_EDGE"
  | "EDGE_FROM_END"
  | "EDGE_TO_START"
  | "CONDITION_HANDLE_REQUIRED"
  | "DUPLICATE_CONDITION_BRANCH";

export interface ConnectInput {
  source: string;
  target: string;
  sourceHandle?: string | null;
}

export interface ConnectOptions {
  allowLoop?: boolean;
}

export type ConnectResult =
  | { ok: true; graph: BuilderGraph }
  | { ok: false; code: BuilderIssueCode; message: string };

export function reaches(graph: BuilderGraph, from: string, to: string): boolean {
  const queue = [from];
  const seen = new Set<string>();
  while (queue.length > 0) {
    const current = queue.shift() as string;
    if (current === to) return true;
    if (seen.has(current)) continue;
    seen.add(current);
    for (const edge of graph.edges) {
      if (edge.source === current) queue.push(edge.target);
    }
  }
  return false;
}

/**
 * Applies the editor's edge rules. The shared validator still runs before a run
 * or export; this function exists to reject mistakes at connect time with a
 * message the user can act on.
 */
export function connectGraph(
  graph: BuilderGraph,
  input: ConnectInput,
  options: ConnectOptions = {},
): ConnectResult {
  const source = graph.nodes.find((node) => node.id === input.source);
  const target = graph.nodes.find((node) => node.id === input.target);

  if (!source || !target) {
    return { ok: false, code: "EDGE_UNKNOWN_NODE", message: "Both endpoints must exist." };
  }
  if (source.id === target.id) {
    return { ok: false, code: "SELF_LOOP", message: "A node cannot connect to itself." };
  }
  if (source.type === "end") {
    return { ok: false, code: "EDGE_FROM_END", message: "The End node has no outgoing edges." };
  }
  if (target.type === "start") {
    return { ok: false, code: "EDGE_TO_START", message: "The Start node has no incoming edges." };
  }

  const handle = input.sourceHandle ?? undefined;
  if (source.type === "condition") {
    if (handle !== "true" && handle !== "false") {
      return {
        ok: false,
        code: "CONDITION_HANDLE_REQUIRED",
        message: "Drag from the true or false handle of a condition node.",
      };
    }
    if (graph.edges.some((edge) => edge.source === source.id && edge.sourceHandle === handle)) {
      return {
        ok: false,
        code: "DUPLICATE_CONDITION_BRANCH",
        message: `The ${handle} branch already has an edge.`,
      };
    }
  } else if (handle !== undefined) {
    return {
      ok: false,
      code: "CONDITION_HANDLE_REQUIRED",
      message: "Only condition nodes have named branches.",
    };
  }

  if (
    graph.edges.some(
      (edge) =>
        edge.source === source.id &&
        edge.target === target.id &&
        (edge.sourceHandle ?? undefined) === handle,
    )
  ) {
    return { ok: false, code: "DUPLICATE_EDGE", message: "That edge already exists." };
  }

  const createsCycle = reaches(graph, target.id, source.id);
  if (createsCycle) {
    if (!options.allowLoop) {
      return {
        ok: false,
        code: "UNEXPECTED_CYCLE",
        message: "That edge creates a loop. Enable loop edges to add it explicitly.",
      };
    }
    if (!graph.settings.maxIterations) {
      return {
        ok: false,
        code: "LOOP_LIMIT_REQUIRED",
        message: "Set maxIterations before adding a loop edge.",
      };
    }
  }

  const edge = workflowEdgeSchema.parse({
    id: nextEdgeId(graph, source.id, target.id),
    source: source.id,
    target: target.id,
    ...(handle ? { sourceHandle: handle } : {}),
    ...(createsCycle ? { label: "loop" } : handle ? { label: handle } : {}),
    isLoop: createsCycle,
  });

  return {
    ok: true,
    graph: { ...graph, edges: [...graph.edges, edge] },
  };
}
