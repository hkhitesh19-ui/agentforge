import { validateWorkflowGraph } from "@agentforge/shared-schema";
import { beforeEach, describe, expect, it } from "vitest";

import { connectGraph, reaches } from "../lib/builder/connect";
import { NODE_META, defaultGraph } from "../lib/builder/defaults";
import { STORAGE_KEY, loadGraph, saveGraph } from "../lib/builder/storage";
import { initialBuilderState, parseGraphJson, useBuilder } from "../lib/builder/store";
import type { BuilderGraph } from "../lib/builder/types";

class MemoryStorage implements Storage {
  private data = new Map<string, string>();

  get length(): number {
    return this.data.size;
  }

  clear(): void {
    this.data.clear();
  }

  getItem(key: string): string | null {
    return this.data.get(key) ?? null;
  }

  key(index: number): string | null {
    return [...this.data.keys()][index] ?? null;
  }

  removeItem(key: string): void {
    this.data.delete(key);
  }

  setItem(key: string, value: string): void {
    this.data.set(key, value);
  }
}

function graphWithCondition(): BuilderGraph {
  return {
    ...defaultGraph(),
    nodes: [
      { id: "start", type: "start", position: { x: 0, y: 0 }, config: {} },
      {
        id: "route",
        type: "condition",
        position: { x: 200, y: 0 },
        config: { expression: "input.intent == 'order_status'" },
      },
      {
        id: "answer",
        type: "llm",
        position: { x: 400, y: 0 },
        config: { model: "mock-llm" },
      },
      { id: "end", type: "end", position: { x: 600, y: 0 }, config: {} },
    ],
    edges: [
      { id: "e1", source: "start", target: "route", isLoop: false },
      { id: "e2", source: "route", target: "answer", sourceHandle: "true", label: "true", isLoop: false },
      { id: "e3", source: "answer", target: "end", isLoop: false },
    ],
  };
}

function graphWithLoopCandidate(): BuilderGraph {
  return {
    ...defaultGraph(),
    nodes: [
      { id: "start", type: "start", position: { x: 0, y: 0 }, config: {} },
      { id: "a", type: "llm", position: { x: 200, y: 0 }, config: { model: "mock-llm" } },
      { id: "b", type: "llm", position: { x: 400, y: 0 }, config: { model: "mock-llm" } },
      { id: "end", type: "end", position: { x: 600, y: 0 }, config: {} },
    ],
    edges: [
      { id: "e1", source: "start", target: "a", isLoop: false },
      { id: "e2", source: "a", target: "b", isLoop: false },
      { id: "e3", source: "b", target: "end", isLoop: false },
    ],
  };
}

beforeEach(() => {
  useBuilder.setState(initialBuilderState());
});

describe("builder graph defaults", () => {
  it("starts from a valid linear workflow", () => {
    const graph = defaultGraph();

    expect(validateWorkflowGraph(graph).ok).toBe(true);
    expect(graph.nodes.map((node) => node.type)).toEqual(["start", "llm", "end"]);
  });

  it("marks nodes the compiler cannot execute yet", () => {
    expect(NODE_META.memory.executable).toBe(false);
    expect(NODE_META.human_approval.executable).toBe(false);
    expect(NODE_META.sub_agent.executable).toBe(false);
    expect(NODE_META.llm.executable).toBe(true);
  });
});

describe("builder store", () => {
  it("adds a node with a unique id, default config and selects it", () => {
    const { addNode } = useBuilder.getState();

    addNode("condition");
    addNode("condition");

    const state = useBuilder.getState();
    const ids = state.graph.nodes.map((node) => node.id);
    expect(ids).toContain("condition-1");
    expect(ids).toContain("condition-2");
    expect(state.selectedNodeId).toBe("condition-2");
    expect(state.graph.nodes.find((node) => node.id === "condition-1")?.config).toEqual({
      expression: "input.intent == 'order_status'",
    });
  });

  it("merges config patches instead of replacing them", () => {
    const { updateNodeConfig } = useBuilder.getState();

    updateNodeConfig("answer", { temperature: 0.2 });

    const node = useBuilder.getState().graph.nodes.find((item) => item.id === "answer");
    expect(node?.config.model).toBe("mock-llm");
    expect(node?.config.temperature).toBe(0.2);
  });

  it("removes a node together with its edges", () => {
    const { removeNode } = useBuilder.getState();

    removeNode("answer");

    const state = useBuilder.getState();
    expect(state.graph.nodes.map((node) => node.id)).toEqual(["start", "end"]);
    expect(state.graph.edges).toEqual([]);
  });

  it("records one history entry per committed move, not per drag frame", () => {
    const { moveNode } = useBuilder.getState();
    const before = useBuilder.getState().past.length;

    moveNode("answer", { x: 10, y: 10 }, { commit: false });
    moveNode("answer", { x: 20, y: 20 }, { commit: false });
    expect(useBuilder.getState().past.length).toBe(before);

    moveNode("answer", { x: 30, y: 30 });
    expect(useBuilder.getState().past.length).toBe(before + 1);
    expect(useBuilder.getState().graph.nodes[1].position).toEqual({ x: 30, y: 30 });
  });

  it("undoes and redoes graph changes", () => {
    const { addNode } = useBuilder.getState();
    addNode("tool");
    expect(useBuilder.getState().graph.nodes).toHaveLength(4);

    useBuilder.getState().undo();
    expect(useBuilder.getState().graph.nodes).toHaveLength(3);

    useBuilder.getState().redo();
    expect(useBuilder.getState().graph.nodes).toHaveLength(4);
    expect(useBuilder.getState().graph.nodes[3].type).toBe("tool");
  });

  it("clears redo history when a new change is made", () => {
    const { addNode, undo } = useBuilder.getState();
    addNode("tool");
    undo();
    expect(useBuilder.getState().future).toHaveLength(1);

    useBuilder.getState().addNode("llm");
    expect(useBuilder.getState().future).toHaveLength(0);
  });

  it("rejects an invalid connection and keeps the graph unchanged", () => {
    const { connect } = useBuilder.getState();
    const before = useBuilder.getState().graph;

    const result = connect({ source: "end", target: "start" });

    expect(result.ok).toBe(false);
    expect(useBuilder.getState().graph).toEqual(before);
    expect(useBuilder.getState().notice).toContain("End node");
  });

  it("validates the graph and reports structural issues", () => {
    const nodes = defaultGraph().nodes.filter((node) => node.type !== "start");
    useBuilder.setState({
      graph: {
        ...defaultGraph(),
        nodes,
        edges: [{ id: "e1", source: "answer", target: "end", isLoop: false }],
      },
    });

    const issues = useBuilder.getState().validate();

    expect(issues.some((issue) => issue.code === "MISSING_START")).toBe(true);
  });
});

describe("connectGraph rules", () => {
  it("detects reachability for cycle checks", () => {
    const graph = graphWithLoopCandidate();

    expect(reaches(graph, "a", "end")).toBe(true);
    expect(reaches(graph, "end", "a")).toBe(false);
  });

  it("rejects self loops, edges from End and edges into Start", () => {
    const graph = defaultGraph();

    expect(connectGraph(graph, { source: "answer", target: "answer" }).ok).toBe(false);
    expect(connectGraph(graph, { source: "end", target: "answer" })).toMatchObject({
      ok: false,
      code: "EDGE_FROM_END",
    });
    expect(connectGraph(graph, { source: "answer", target: "start" })).toMatchObject({
      ok: false,
      code: "EDGE_TO_START",
    });
  });

  it("rejects duplicate edges", () => {
    const result = connectGraph(defaultGraph(), { source: "answer", target: "end" });

    expect(result).toMatchObject({ ok: false, code: "DUPLICATE_EDGE" });
  });

  it("requires a true/false handle for condition edges", () => {
    const graph = graphWithCondition();

    expect(connectGraph(graph, { source: "route", target: "end" })).toMatchObject({
      ok: false,
      code: "CONDITION_HANDLE_REQUIRED",
    });
  });

  it("rejects a second edge on the same condition branch", () => {
    const graph = graphWithCondition();

    const result = connectGraph(graph, {
      source: "route",
      target: "end",
      sourceHandle: "true",
    });

    expect(result).toMatchObject({ ok: false, code: "DUPLICATE_CONDITION_BRANCH" });
  });

  it("adds the other condition branch", () => {
    const graph = graphWithCondition();

    const result = connectGraph(graph, {
      source: "route",
      target: "end",
      sourceHandle: "false",
    });

    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.graph.edges.at(-1)?.sourceHandle).toBe("false");
    }
  });

  it("rejects an unintended cycle", () => {
    const result = connectGraph(graphWithLoopCandidate(), { source: "b", target: "a" });

    expect(result).toMatchObject({ ok: false, code: "UNEXPECTED_CYCLE" });
  });

  it("adds a loop only when allowed and an iteration limit exists", () => {
    const withoutLimit: BuilderGraph = {
      ...graphWithLoopCandidate(),
      settings: { maxSteps: 20, timeoutMs: 60_000 },
    };
    expect(connectGraph(withoutLimit, { source: "b", target: "a" }, { allowLoop: true })).toMatchObject({
      ok: false,
      code: "LOOP_LIMIT_REQUIRED",
    });

    const result = connectGraph(graphWithLoopCandidate(), { source: "b", target: "a" }, { allowLoop: true });
    expect(result.ok).toBe(true);
    if (result.ok) {
      const edge = result.graph.edges.at(-1);
      expect(edge?.isLoop).toBe(true);
      expect(edge?.label).toBe("loop");
      expect(validateWorkflowGraph(result.graph).ok).toBe(true);
    }
  });
});

describe("JSON import and export", () => {
  it("round-trips a valid document", () => {
    const graph = defaultGraph();

    const result = parseGraphJson(JSON.stringify(graph));

    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.graph).toEqual(graph);
    }
  });

  it("rejects malformed JSON", () => {
    const result = parseGraphJson("{ nope");

    expect(result).toMatchObject({ ok: false });
    if (!result.ok) {
      expect(result.issues[0].code).toBe("INVALID_DOCUMENT");
    }
  });

  it("imports a draft without a start node but reports the issue", () => {
    const graph = { ...defaultGraph(), nodes: defaultGraph().nodes.filter((node) => node.type !== "start") };

    const result = parseGraphJson(JSON.stringify(graph));

    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.issues.map((issue) => issue.code)).toContain("MISSING_START");
    }
  });

  it("imports an orphan node as a draft and flags it on validate", () => {
    const graph: BuilderGraph = {
      ...defaultGraph(),
      nodes: [
        ...defaultGraph().nodes,
        { id: "spare", type: "llm", position: { x: 0, y: 300 }, config: { model: "mock-llm" } },
      ],
    };

    const imported = useBuilder.getState().importJson(JSON.stringify(graph));
    expect(imported.ok).toBe(true);
    expect(imported.issues.map((issue) => issue.code)).toContain("UNREACHABLE_NODE");
    expect(useBuilder.getState().graph.nodes).toHaveLength(4);
  });

  it("imports through the store and resets selection", () => {
    const graph = { ...defaultGraph(), name: "Imported" };

    const result = useBuilder.getState().importJson(JSON.stringify(graph));

    expect(result.ok).toBe(true);
    expect(useBuilder.getState().graph.name).toBe("Imported");
    expect(useBuilder.getState().selectedNodeId).toBeNull();
  });
});

describe("local storage", () => {
  it("saves and reloads a graph", () => {
    const storage = new MemoryStorage();
    const graph = defaultGraph();

    const saved = saveGraph(storage, graph);
    const loaded = loadGraph(storage);

    expect(saved?.savedAt).toBeTruthy();
    expect(loaded.graph).toEqual(graph);
    expect(storage.getItem(STORAGE_KEY)).toBeTruthy();
  });

  it("reports a missing save instead of throwing", () => {
    expect(loadGraph(new MemoryStorage())).toEqual({ error: "No saved graph found." });
    expect(loadGraph(undefined)).toEqual({ error: "Browser storage is not available." });
  });

  it("rejects corrupt saved data", () => {
    const storage = new MemoryStorage();
    storage.setItem(STORAGE_KEY, "not json");

    expect(loadGraph(storage)).toEqual({ error: "Saved data is corrupt." });
  });

  it("reloads a saved draft that is not yet runnable", () => {
    const storage = new MemoryStorage();
    const draft: BuilderGraph = {
      ...defaultGraph(),
      nodes: [
        ...defaultGraph().nodes,
        { id: "spare", type: "condition", position: { x: 0, y: 300 }, config: { expression: "true" } },
      ],
    };

    saveGraph(storage, draft);
    const loaded = loadGraph(storage);

    expect(loaded.graph?.nodes).toHaveLength(4);
    expect(loaded.error).toBeUndefined();
  });
});
