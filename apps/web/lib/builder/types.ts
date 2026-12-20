import type { NodeType, WorkflowGraph } from "@agentforge/shared-schema";

/**
 * Editor-side graph. Node config is an unvalidated record so a half-typed form
 * never corrupts the store; `validateWorkflowGraph` runs on demand and before a
 * run or export.
 */
export interface BuilderNode {
  id: string;
  type: NodeType;
  label?: string;
  position: { x: number; y: number };
  config: Record<string, unknown>;
}

export interface BuilderEdge {
  id: string;
  source: string;
  target: string;
  sourceHandle?: string;
  label?: string;
  isLoop: boolean;
}

export interface BuilderSettings {
  maxSteps: number;
  timeoutMs: number;
  maxIterations?: number;
}

export interface BuilderGraph {
  schemaVersion: "1";
  name: string;
  description?: string;
  nodes: BuilderNode[];
  edges: BuilderEdge[];
  settings: BuilderSettings;
}

export function toBuilderGraph(graph: WorkflowGraph): BuilderGraph {
  return {
    schemaVersion: graph.schemaVersion,
    name: graph.name,
    ...(graph.description ? { description: graph.description } : {}),
    nodes: graph.nodes.map((node) => ({
      id: node.id,
      type: node.type,
      ...(node.label ? { label: node.label } : {}),
      position: node.position ?? { x: 0, y: 0 },
      config: { ...node.config } as Record<string, unknown>,
    })),
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      ...(edge.sourceHandle ? { sourceHandle: edge.sourceHandle } : {}),
      ...(edge.label ? { label: edge.label } : {}),
      isLoop: edge.isLoop,
    })),
    settings: {
      maxSteps: graph.settings.maxSteps,
      timeoutMs: graph.settings.timeoutMs,
      ...(graph.settings.maxIterations !== undefined
        ? { maxIterations: graph.settings.maxIterations }
        : {}),
    },
  };
}

export interface BuilderIssue {
  code: string;
  message: string;
  nodeId?: string;
  edgeId?: string;
  path?: string;
}
