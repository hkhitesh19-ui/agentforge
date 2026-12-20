import { WORKFLOW_SCHEMA_VERSION, validateWorkflowGraph } from "@agentforge/shared-schema";
import { describe, expect, it } from "vitest";

import { sampleWorkflow, sampleWorkflowWithCycle } from "../lib/sample-workflow";

describe("sample workflow used by the landing page", () => {
  it("is accepted by the shared contract", () => {
    const result = validateWorkflowGraph(sampleWorkflow);

    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.graph.schemaVersion).toBe(WORKFLOW_SCHEMA_VERSION);
      expect(result.graph.nodes).toHaveLength(5);
    }
  });

  it("detects the deliberately unflagged cycle", () => {
    const result = validateWorkflowGraph(sampleWorkflowWithCycle);

    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.issues.map((issue) => issue.code)).toContain("UNEXPECTED_CYCLE");
    }
  });
});
