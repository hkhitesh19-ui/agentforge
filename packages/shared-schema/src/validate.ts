import { ZodError } from "zod";

import {
  workflowGraphSchema,
  type GraphIssueCode,
  type WorkflowEdge,
  type WorkflowGraph,
} from "./workflow";

export type IssueCode = GraphIssueCode | "INVALID_DOCUMENT";

export interface WorkflowIssue {
  code: IssueCode;
  message: string;
  nodeId?: string;
  edgeId?: string;
  path?: string;
}

export type WorkflowValidation =
  | { ok: true; graph: WorkflowGraph; issues: [] }
  | { ok: false; graph: null; issues: WorkflowIssue[] };

const MAX_REPORTED_ISSUES = 50;

/**
 * Single entry point used by the builder UI and (through the mirrored Pydantic
 * implementation) by the API: parse the document, then apply graph rules that
 * JSON Schema alone cannot express (single start, reachability, cycles).
 */
export function validateWorkflowGraph(input: unknown): WorkflowValidation {
  const parsed = workflowGraphSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, graph: null, issues: documentIssues(parsed.error) };
  }

  const issues = structuralIssues(parsed.data);
  if (issues.length > 0) {
    return { ok: false, graph: null, issues: issues.slice(0, MAX_REPORTED_ISSUES) };
  }
  return { ok: true, graph: parsed.data, issues: [] };
}

function documentIssues(error: ZodError): WorkflowIssue[] {
  return error.issues.slice(0, MAX_REPORTED_ISSUES).map((issue) => ({
    code: "INVALID_DOCUMENT",
    message: issue.message,
    path: issue.path.length > 0 ? issue.path.join(".") : undefined,
  }));
}

function structuralIssues(graph: WorkflowGraph): WorkflowIssue[] {
  const issues: WorkflowIssue[] = [];
  const nodeIds = new Set<string>();

  for (const node of graph.nodes) {
    if (nodeIds.has(node.id)) {
      issues.push({
        code: "DUPLICATE_NODE_ID",
        message: `Node id "${node.id}" is used more than once.`,
        nodeId: node.id,
      });
    }
    nodeIds.add(node.id);
  }

  const starts = graph.nodes.filter((node) => node.type === "start");
  const ends = graph.nodes.filter((node) => node.type === "end");

  if (starts.length === 0) {
    issues.push({ code: "MISSING_START", message: "Workflow needs exactly one start node." });
  }
  if (starts.length > 1) {
    issues.push({
      code: "MULTIPLE_START",
      message: `Workflow has ${starts.length} start nodes; exactly one is allowed.`,
    });
  }
  if (ends.length === 0) {
    issues.push({ code: "MISSING_END", message: "Workflow needs at least one end node." });
  }

  const edgeIds = new Set<string>();
  for (const edge of graph.edges) {
    if (edgeIds.has(edge.id)) {
      issues.push({
        code: "DUPLICATE_EDGE_ID",
        message: `Edge id "${edge.id}" is used more than once.`,
        edgeId: edge.id,
      });
    }
    edgeIds.add(edge.id);

    if (edge.source === edge.target) {
      issues.push({
        code: "SELF_LOOP",
        message: `Edge "${edge.id}" connects node "${edge.source}" to itself.`,
        edgeId: edge.id,
        nodeId: edge.source,
      });
    }

    const unknown = [edge.source, edge.target].filter((id) => !nodeIds.has(id));
    if (unknown.length > 0) {
      issues.push({
        code: "EDGE_UNKNOWN_NODE",
        message: `Edge "${edge.id}" references unknown node(s): ${unknown.join(", ")}.`,
        edgeId: edge.id,
      });
    }
  }

  const usableEdges = graph.edges.filter(
    (edge) => nodeIds.has(edge.source) && nodeIds.has(edge.target) && edge.source !== edge.target,
  );

  for (const start of starts) {
    if (graph.edges.some((edge) => edge.target === start.id)) {
      issues.push({
        code: "START_HAS_INCOMING",
        message: `Start node "${start.id}" must not have incoming edges.`,
        nodeId: start.id,
      });
    }
  }

  for (const end of ends) {
    if (graph.edges.some((edge) => edge.source === end.id)) {
      issues.push({
        code: "END_HAS_OUTGOING",
        message: `End node "${end.id}" must not have outgoing edges.`,
        nodeId: end.id,
      });
    }
  }

  if (starts.length === 1) {
    const reachable = reachableFrom(starts[0].id, usableEdges);
    for (const node of graph.nodes) {
      if (!reachable.has(node.id)) {
        issues.push({
          code: "UNREACHABLE_NODE",
          message: `Node "${node.id}" cannot be reached from the start node.`,
          nodeId: node.id,
        });
      }
    }
  }

  const edgesById = new Map(graph.edges.map((edge) => [edge.id, edge]));
  for (const cycle of findCycles(usableEdges)) {
    const hasLoopEdge = cycle.some((id) => edgesById.get(id)?.isLoop === true);
    if (!hasLoopEdge) {
      issues.push({
        code: "UNEXPECTED_CYCLE",
        message: `Cycle ${cycle.join(" -> ")} is not an explicit loop. Mark the back edge with isLoop and set settings.maxIterations.`,
        edgeId: cycle[0],
      });
    }
  }

  const loopEdges = graph.edges.filter((edge) => edge.isLoop);
  if (loopEdges.length > 0 && graph.settings.maxIterations === undefined) {
    issues.push({
      code: "LOOP_LIMIT_REQUIRED",
      message: "Workflows with loop edges must set settings.maxIterations.",
      edgeId: loopEdges[0].id,
    });
  }

  for (const edge of loopEdges) {
    if (edge.source === edge.target) {
      continue;
    }
    if (!hasPath(edge.target, edge.source, usableEdges)) {
      issues.push({
        code: "LOOP_EDGE_OUTSIDE_CYCLE",
        message: `Edge "${edge.id}" is marked isLoop but does not return to its source node.`,
        edgeId: edge.id,
      });
    }
  }

  return issues;
}

function buildAdjacency(edges: WorkflowEdge[]): Map<string, WorkflowEdge[]> {
  const adjacency = new Map<string, WorkflowEdge[]>();
  for (const edge of edges) {
    const outgoing = adjacency.get(edge.source);
    if (outgoing) {
      outgoing.push(edge);
    } else {
      adjacency.set(edge.source, [edge]);
    }
  }
  return adjacency;
}

function reachableFrom(startId: string, edges: WorkflowEdge[]): Set<string> {
  const adjacency = buildAdjacency(edges);
  const visited = new Set<string>([startId]);
  const queue = [startId];

  while (queue.length > 0) {
    const current = queue.shift() as string;
    for (const edge of adjacency.get(current) ?? []) {
      if (!visited.has(edge.target)) {
        visited.add(edge.target);
        queue.push(edge.target);
      }
    }
  }
  return visited;
}

function hasPath(from: string, to: string, edges: WorkflowEdge[]): boolean {
  return reachableFrom(from, edges).has(to);
}

/** Returns each distinct cycle as the ordered list of edge ids that form it. */
function findCycles(edges: WorkflowEdge[]): string[][] {
  const adjacency = buildAdjacency(edges);
  const state = new Map<string, 0 | 1 | 2>();
  const path: WorkflowEdge[] = [];
  const cycles: string[][] = [];
  const seen = new Set<string>();

  const visit = (nodeId: string): void => {
    state.set(nodeId, 1);
    for (const edge of adjacency.get(nodeId) ?? []) {
      const nextState = state.get(edge.target) ?? 0;
      if (nextState === 1) {
        const cycleStart = path.findIndex((candidate) => candidate.source === edge.target);
        const cycle = [...path.slice(cycleStart).map((candidate) => candidate.id), edge.id];
        const key = [...cycle].sort().join("|");
        if (!seen.has(key)) {
          seen.add(key);
          cycles.push(cycle);
        }
      } else if (nextState === 0) {
        path.push(edge);
        visit(edge.target);
        path.pop();
      }
    }
    state.set(nodeId, 2);
  };

  for (const nodeId of adjacency.keys()) {
    if ((state.get(nodeId) ?? 0) === 0) {
      visit(nodeId);
    }
  }
  return cycles;
}
