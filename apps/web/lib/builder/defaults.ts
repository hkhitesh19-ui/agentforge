import { NODE_TYPES, WORKFLOW_SCHEMA_VERSION, type NodeType } from "@agentforge/shared-schema";

import type { BuilderGraph, BuilderNode } from "./types";

export const NODE_META: Record<
  NodeType,
  { label: string; description: string; executable: boolean }
> = {
  start: { label: "Start", description: "Entry point. Receives the run input.", executable: true },
  llm: { label: "LLM", description: "Calls a model, optionally with tools.", executable: true },
  tool: { label: "Tool", description: "Runs one registered tool.", executable: true },
  condition: {
    label: "Condition",
    description: "Routes on a true/false expression.",
    executable: true,
  },
  memory: {
    label: "Memory",
    description: "Session or vector memory. Validated, not executable yet.",
    executable: false,
  },
  human_approval: {
    label: "Human approval",
    description: "Pauses for a person. Validated, not executable yet.",
    executable: false,
  },
  sub_agent: {
    label: "Sub-agent",
    description: "Delegates to another workflow. Validated, not executable yet.",
    executable: false,
  },
  end: { label: "End", description: "Produces the final output.", executable: true },
};

export interface FieldSpec {
  key: string;
  label: string;
  kind: "text" | "number" | "textarea" | "json" | "list" | "select";
  placeholder?: string;
  options?: string[];
  help?: string;
}

export const NODE_FIELDS: Record<NodeType, FieldSpec[]> = {
  start: [
    {
      key: "inputExample",
      label: "Example input (JSON)",
      kind: "json",
      help: "Documentation only; shown to whoever tests the workflow.",
    },
  ],
  llm: [
    { key: "model", label: "Model", kind: "text", placeholder: "mock-llm" },
    { key: "systemPrompt", label: "System prompt", kind: "textarea" },
    { key: "temperature", label: "Temperature", kind: "number" },
    { key: "maxTokens", label: "Max tokens", kind: "number" },
    {
      key: "tools",
      label: "Tools",
      kind: "list",
      help: "Comma-separated registry names, e.g. demo.order_status",
    },
  ],
  tool: [
    { key: "toolName", label: "Tool name", kind: "text", placeholder: "demo.order_status" },
    {
      key: "arguments",
      label: "Arguments (JSON)",
      kind: "json",
      help: "Use \"input.field\" to reference the run input.",
    },
  ],
  condition: [
    {
      key: "expression",
      label: "Expression",
      kind: "textarea",
      help: "e.g. input.intent == 'order_status'",
    },
  ],
  memory: [
    { key: "strategy", label: "Strategy", kind: "select", options: ["session", "vector"] },
    { key: "namespace", label: "Namespace", kind: "text" },
  ],
  human_approval: [
    { key: "prompt", label: "Prompt", kind: "textarea" },
    { key: "timeoutMs", label: "Timeout (ms)", kind: "number" },
  ],
  sub_agent: [
    { key: "workflowId", label: "Workflow id", kind: "text" },
    { key: "instructions", label: "Instructions", kind: "textarea" },
    { key: "maxSteps", label: "Max steps", kind: "number" },
  ],
  end: [
    {
      key: "outputKey",
      label: "Output key",
      kind: "text",
      help: "Optional key to pick from the previous node output.",
    },
  ],
};

export function defaultConfigFor(type: NodeType): Record<string, unknown> {
  switch (type) {
    case "llm":
      return {
        model: "mock-llm",
        systemPrompt: "You are a helpful assistant. Be concise.",
      };
    case "tool":
      return { toolName: "demo.order_status", arguments: { orderId: "input.orderId" } };
    case "condition":
      return { expression: "input.intent == 'order_status'" };
    case "memory":
      return { strategy: "session" };
    case "human_approval":
      return { prompt: "Approve this step?" };
    case "sub_agent":
      return { instructions: "Summarise the input." };
    default:
      return {};
  }
}

export function nextNodeId(graph: BuilderGraph, type: NodeType): string {
  let index = 1;
  while (graph.nodes.some((node) => node.id === `${type}-${index}`)) {
    index += 1;
  }
  return `${type}-${index}`;
}

export function newNode(graph: BuilderGraph, type: NodeType): BuilderNode {
  const count = graph.nodes.length;
  return {
    id: nextNodeId(graph, type),
    type,
    label: NODE_META[type].label,
    position: { x: 80 + (count % 4) * 240, y: 80 + Math.floor(count / 4) * 160 },
    config: defaultConfigFor(type),
  };
}

export function nextEdgeId(graph: BuilderGraph, source: string, target: string): string {
  const base = `edge-${source}-${target}`;
  let candidate = base;
  let index = 2;
  while (graph.edges.some((edge) => edge.id === candidate)) {
    candidate = `${base}-${index}`;
    index += 1;
  }
  return candidate;
}

export function defaultGraph(): BuilderGraph {
  return {
    schemaVersion: WORKFLOW_SCHEMA_VERSION,
    name: "Untitled agent",
    nodes: [
      {
        id: "start",
        type: "start",
        label: "Start",
        position: { x: 0, y: 140 },
        config: {},
      },
      {
        id: "answer",
        type: "llm",
        label: "Answer",
        position: { x: 260, y: 140 },
        config: {
          model: "mock-llm",
          systemPrompt: "You are a helpful support assistant. Be concise.",
        },
      },
      {
        id: "end",
        type: "end",
        label: "End",
        position: { x: 520, y: 140 },
        config: { outputKey: "text" },
      },
    ],
    edges: [
      { id: "edge-start-answer", source: "start", target: "answer", isLoop: false },
      { id: "edge-answer-end", source: "answer", target: "end", isLoop: false },
    ],
    settings: { maxSteps: 10, timeoutMs: 30_000, maxIterations: 3 },
  };
}

export function emptyGraph(): BuilderGraph {
  return {
    schemaVersion: WORKFLOW_SCHEMA_VERSION,
    name: "Untitled agent",
    nodes: [],
    edges: [],
    settings: { maxSteps: 20, timeoutMs: 60_000 },
  };
}

export const ALL_NODE_TYPES: readonly NodeType[] = NODE_TYPES;
