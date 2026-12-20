import type { WorkflowGraph } from "@agentforge/shared-schema";

/**
 * The workflow the chat page runs. It is deliberately linear and uses the mock
 * provider so the demo works without API keys. Richer templates arrive in P10.
 */
export const chatWorkflow: WorkflowGraph = {
  schemaVersion: "1",
  name: "Support chat (mock)",
  nodes: [
    { id: "start", type: "start", config: {} },
    {
      id: "answer",
      type: "llm",
      config: {
        model: "mock-llm",
        systemPrompt:
          "You are a support assistant for a small online shop. Be concise and honest about what you do not know.",
      },
    },
    { id: "end", type: "end", config: { outputKey: "text" } },
  ],
  edges: [
    { id: "e1", source: "start", target: "answer", isLoop: false },
    { id: "e2", source: "answer", target: "end", isLoop: false },
  ],
  settings: { maxSteps: 10, timeoutMs: 30000 },
};
