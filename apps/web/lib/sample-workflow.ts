/**
 * Sample graph rendered on the landing page and used in the web test suite.
 * It is plain workflow JSON - the same document the API will accept in P1.
 */
export const sampleWorkflow = {
  schemaVersion: "1",
  name: "Shop order assistant (sample)",
  description: "Start -> condition -> tool or LLM -> end",
  nodes: [
    { id: "start", type: "start", label: "Customer question", position: { x: 0, y: 120 } },
    {
      id: "classify",
      type: "condition",
      label: "Order status question?",
      config: { expression: "input.intent == 'order_status'" },
      position: { x: 220, y: 120 },
    },
    {
      id: "lookup",
      type: "tool",
      label: "Look up order",
      config: { toolName: "orders.lookup", arguments: { orderId: "input.orderId" } },
      position: { x: 460, y: 40 },
    },
    {
      id: "answer",
      type: "llm",
      label: "Write answer",
      config: { model: "mock-llm", systemPrompt: "Answer only from tool results." },
      position: { x: 460, y: 220 },
    },
    { id: "end", type: "end", label: "Done", config: { outputKey: "text" }, position: { x: 700, y: 120 } },
  ],
  edges: [
    { id: "e1", source: "start", target: "classify" },
    { id: "e2", source: "classify", target: "lookup", sourceHandle: "true" },
    { id: "e3", source: "classify", target: "answer", sourceHandle: "false" },
    { id: "e4", source: "lookup", target: "end" },
    { id: "e5", source: "answer", target: "end" },
  ],
  settings: { maxSteps: 8, timeoutMs: 30000 },
} as const;

/** Same graph with a back edge that was not marked as an explicit loop. */
export const sampleWorkflowWithCycle = {
  ...sampleWorkflow,
  name: "Sample with an accidental cycle",
  edges: [...sampleWorkflow.edges, { id: "e-back", source: "answer", target: "classify" }],
} as const;
