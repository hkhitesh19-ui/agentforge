import { workflowGraphSchema } from "@agentforge/shared-schema";

import { toBuilderGraph, type BuilderGraph } from "./types";

export const STORAGE_KEY = "agentforge.builder.graph.v1";

export interface SaveResult {
  savedAt: string;
}

export interface LoadResult {
  graph?: BuilderGraph;
  savedAt?: string;
  error?: string;
}

/** Local-only persistence. Server-side drafts arrive with versioning in P6. */
export function saveGraph(
  storage: Storage | undefined,
  graph: BuilderGraph,
): SaveResult | null {
  if (!storage) return null;
  const savedAt = new Date().toISOString();
  try {
    storage.setItem(STORAGE_KEY, JSON.stringify({ graph, savedAt }));
    return { savedAt };
  } catch {
    return null;
  }
}

export function loadGraph(storage: Storage | undefined): LoadResult {
  if (!storage) return { error: "Browser storage is not available." };
  let raw: string | null = null;
  try {
    raw = storage.getItem(STORAGE_KEY);
  } catch {
    return { error: "Browser storage is not readable." };
  }
  if (!raw) return { error: "No saved graph found." };

  try {
    const parsed = JSON.parse(raw) as { graph?: unknown; savedAt?: string };
    const document = workflowGraphSchema.safeParse(parsed.graph);
    if (!document.success) {
      return { error: "The saved data is not a valid workflow document." };
    }
    return {
      graph: toBuilderGraph(document.data),
      ...(parsed.savedAt ? { savedAt: parsed.savedAt } : {}),
    };
  } catch {
    return { error: "Saved data is corrupt." };
  }
}
