import {
  validateWorkflowGraph,
  workflowGraphSchema,
  type NodeType,
  type WorkflowIssue,
} from "@agentforge/shared-schema";
import { create } from "zustand";

import {
  connectGraph,
  type ConnectInput,
  type ConnectOptions,
  type ConnectResult,
} from "./connect";
import { defaultGraph, newNode } from "./defaults";
import {
  toBuilderGraph,
  type BuilderGraph,
  type BuilderIssue,
  type BuilderSettings,
} from "./types";

const HISTORY_LIMIT = 50;

export interface BuilderState {
  graph: BuilderGraph;
  selectedNodeId: string | null;
  past: BuilderGraph[];
  future: BuilderGraph[];
  issues: BuilderIssue[];
  notice: string | null;
  savedAt: string | null;
}

export interface BuilderActions {
  addNode: (type: NodeType) => void;
  selectNode: (id: string | null) => void;
  updateNodeConfig: (id: string, patch: Record<string, unknown>) => void;
  updateNodeLabel: (id: string, label: string) => void;
  moveNode: (
    id: string,
    position: { x: number; y: number },
    options?: { commit?: boolean },
  ) => void;
  removeNode: (id: string) => void;
  connect: (input: ConnectInput, options?: ConnectOptions) => ConnectResult;
  removeEdge: (id: string) => void;
  updateSettings: (patch: Partial<BuilderSettings>) => void;
  rename: (name: string) => void;
  undo: () => void;
  redo: () => void;
  validate: () => BuilderIssue[];
  importJson: (text: string) => { ok: boolean; issues: BuilderIssue[] };
  replaceGraph: (graph: BuilderGraph) => void;
  newGraph: () => void;
  markSaved: (at: string | null) => void;
  dismissNotice: () => void;
}

export type BuilderStore = BuilderState & BuilderActions;

export function initialBuilderState(graph: BuilderGraph = defaultGraph()): BuilderState {
  return {
    graph,
    selectedNodeId: null,
    past: [],
    future: [],
    issues: [],
    notice: null,
    savedAt: null,
  };
}

function commit(
  state: BuilderState,
  graph: BuilderGraph,
  extra: Partial<BuilderState> = {},
): Partial<BuilderStore> {
  return {
    graph,
    past: [...state.past, state.graph].slice(-HISTORY_LIMIT),
    future: [],
    issues: [],
    notice: null,
    ...extra,
  };
}

function asBuilderIssues(issues: WorkflowIssue[]): BuilderIssue[] {
  return issues.map((issue) => ({
    code: issue.code,
    message: issue.message,
    ...(issue.nodeId ? { nodeId: issue.nodeId } : {}),
    ...(issue.edgeId ? { edgeId: issue.edgeId } : {}),
    ...(issue.path ? { path: issue.path } : {}),
  }));
}

/**
 * Editors must accept drafts. Import checks the document shape (Zod) and
 * returns structural problems as warnings; full graph rules are enforced by
 * `validate()` and before a run, not by loading a file.
 */
export function parseGraphJson(
  text: string,
): { ok: true; graph: BuilderGraph; issues: BuilderIssue[] } | { ok: false; issues: BuilderIssue[] } {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return {
      ok: false,
      issues: [{ code: "INVALID_DOCUMENT", message: "The text is not valid JSON." }],
    };
  }

  const document = workflowGraphSchema.safeParse(parsed);
  if (!document.success) {
    return {
      ok: false,
      issues: document.error.issues.slice(0, 50).map((issue) => ({
        code: "INVALID_DOCUMENT",
        message: issue.message,
        ...(issue.path.length > 0 ? { path: issue.path.join(".") } : {}),
      })),
    };
  }

  const graph = toBuilderGraph(document.data);
  const structural = validateWorkflowGraph(document.data);
  return {
    ok: true,
    graph,
    issues: structural.ok ? [] : asBuilderIssues(structural.issues),
  };
}

export const useBuilder = create<BuilderStore>((set, get) => ({
  ...initialBuilderState(),

  addNode: (type) =>
    set((state) => {
      const node = newNode(state.graph, type);
      return commit(
        state,
        { ...state.graph, nodes: [...state.graph.nodes, node] },
        { selectedNodeId: node.id },
      );
    }),

  selectNode: (id) => set({ selectedNodeId: id }),

  updateNodeConfig: (id, patch) =>
    set((state) => {
      const nodes = state.graph.nodes.map((node) =>
        node.id === id ? { ...node, config: { ...node.config, ...patch } } : node,
      );
      return commit(state, { ...state.graph, nodes });
    }),

  updateNodeLabel: (id, label) =>
    set((state) => {
      const nodes = state.graph.nodes.map((node) =>
        node.id === id ? { ...node, label } : node,
      );
      return commit(state, { ...state.graph, nodes });
    }),

  moveNode: (id, position, options = {}) =>
    set((state) => {
      const nodes = state.graph.nodes.map((node) =>
        node.id === id ? { ...node, position } : node,
      );
      const graph = { ...state.graph, nodes };
      if (options.commit === false) {
        return { graph };
      }
      return commit(state, graph);
    }),

  removeNode: (id) =>
    set((state) =>
      commit(
        state,
        {
          ...state.graph,
          nodes: state.graph.nodes.filter((node) => node.id !== id),
          edges: state.graph.edges.filter(
            (edge) => edge.source !== id && edge.target !== id,
          ),
        },
        { selectedNodeId: state.selectedNodeId === id ? null : state.selectedNodeId },
      ),
    ),

  connect: (input, options) => {
    const result = connectGraph(get().graph, input, options);
    if (!result.ok) {
      set({
        notice: result.message,
        issues: [{ code: result.code, message: result.message }],
      });
      return result;
    }
    set((state) => commit(state, result.graph));
    return result;
  },

  removeEdge: (id) =>
    set((state) =>
      commit(state, {
        ...state.graph,
        edges: state.graph.edges.filter((edge) => edge.id !== id),
      }),
    ),

  updateSettings: (patch) =>
    set((state) =>
      commit(state, {
        ...state.graph,
        settings: { ...state.graph.settings, ...patch },
      }),
    ),

  rename: (name) => set((state) => commit(state, { ...state.graph, name })),

  undo: () =>
    set((state) => {
      if (state.past.length === 0) return {};
      const previous = state.past[state.past.length - 1];
      return {
        graph: previous,
        past: state.past.slice(0, -1),
        future: [state.graph, ...state.future].slice(0, HISTORY_LIMIT),
        selectedNodeId: null,
        issues: [],
        notice: null,
      };
    }),

  redo: () =>
    set((state) => {
      if (state.future.length === 0) return {};
      const [next, ...rest] = state.future;
      return {
        graph: next,
        past: [...state.past, state.graph].slice(-HISTORY_LIMIT),
        future: rest,
        selectedNodeId: null,
        issues: [],
        notice: null,
      };
    }),

  validate: () => {
    const result = validateWorkflowGraph(get().graph);
    const issues = result.ok ? [] : asBuilderIssues(result.issues);
    set({
      issues,
      notice: result.ok ? "Graph is valid." : null,
    });
    return issues;
  },

  importJson: (text) => {
    const result = parseGraphJson(text);
    if (!result.ok) {
      set({ issues: result.issues, notice: "Import failed. See the issues below." });
      return { ok: false, issues: result.issues };
    }
    set((state) => ({
      ...commit(state, result.graph, { selectedNodeId: null }),
      issues: result.issues,
      notice:
        result.issues.length > 0
          ? `Imported with ${result.issues.length} validation issue(s).`
          : "Graph imported.",
    }));
    return { ok: true, issues: result.issues };
  },

  replaceGraph: (graph) => set((state) => commit(state, graph, { selectedNodeId: null })),

  newGraph: () => set(initialBuilderState()),

  markSaved: (at) => set({ savedAt: at }),

  dismissNotice: () => set({ notice: null }),
}));
