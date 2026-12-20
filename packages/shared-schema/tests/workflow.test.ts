import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  GRAPH_ISSUE_CODES,
  WORKFLOW_SCHEMA_VERSION,
  validateWorkflowGraph,
  workflowGraphSchema,
} from "../src";

const fixturesDir = resolve(dirname(fileURLToPath(import.meta.url)), "../fixtures");

interface FixtureCase {
  file: string;
  valid: boolean;
  errors: string[];
}

interface FixtureManifest {
  version: number;
  cases: FixtureCase[];
}

const manifest = JSON.parse(
  readFileSync(resolve(fixturesDir, "manifest.json"), "utf8"),
) as FixtureManifest;

function readFixture(file: string): unknown {
  return JSON.parse(readFileSync(resolve(fixturesDir, file), "utf8"));
}

describe("shared fixtures (Zod side)", () => {
  it("manifest covers both valid and invalid documents", () => {
    expect(manifest.cases.some((testCase) => testCase.valid)).toBe(true);
    expect(manifest.cases.some((testCase) => !testCase.valid)).toBe(true);
  });

  for (const testCase of manifest.cases) {
    it(`${testCase.valid ? "accepts" : "rejects"} ${testCase.file}`, () => {
      const result = validateWorkflowGraph(readFixture(testCase.file));
      expect(result.ok).toBe(testCase.valid);

      if (!result.ok) {
        const codes = result.issues.map((issue) => issue.code);
        for (const expected of testCase.errors) {
          expect(codes).toContain(expected);
        }
      }
    });
  }

  it("only references exported issue codes", () => {
    const known = new Set<string>([...GRAPH_ISSUE_CODES, "INVALID_DOCUMENT"]);
    for (const testCase of manifest.cases) {
      for (const code of testCase.errors) {
        expect(known.has(code)).toBe(true);
      }
    }
  });
});

describe("schema defaults and strictness", () => {
  it("applies documented defaults for settings and edges", () => {
    const parsed = workflowGraphSchema.parse(readFixture("valid/branching.json"));
    expect(parsed.schemaVersion).toBe(WORKFLOW_SCHEMA_VERSION);
    expect(parsed.settings.maxSteps).toBe(20);
    expect(parsed.settings.timeoutMs).toBe(60_000);
    expect(parsed.edges.every((edge) => edge.isLoop === false)).toBe(true);
  });

  it("keeps an explicit iteration limit on loop workflows", () => {
    const result = validateWorkflowGraph(readFixture("valid/loop-with-limit.json"));
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.graph.settings.maxIterations).toBe(5);
    }
  });

  it("rejects unknown top-level fields instead of silently dropping them", () => {
    const input = readFixture("valid/basic-linear.json") as Record<string, unknown>;
    const result = validateWorkflowGraph({ ...input, unexpectedField: true });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.issues.map((issue) => issue.code)).toContain("INVALID_DOCUMENT");
    }
  });

  it("rejects node configs with unknown keys", () => {
    const input = readFixture("valid/basic-linear.json") as {
      nodes: Array<Record<string, unknown>>;
    };
    const [startNode, llmNode, endNode] = input.nodes;
    const result = validateWorkflowGraph({
      ...input,
      nodes: [
        startNode,
        { ...llmNode, config: { ...(llmNode.config as object), magicKey: "nope" } },
        endNode,
      ],
    });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.issues[0].code).toBe("INVALID_DOCUMENT");
    }
  });

  it("reports a cycle as a loop hint when the back edge is not flagged", () => {
    const result = validateWorkflowGraph(readFixture("invalid/cycle-without-loop-flag.json"));
    expect(result.ok).toBe(false);
    if (!result.ok) {
      const issue = result.issues.find((candidate) => candidate.code === "UNEXPECTED_CYCLE");
      expect(issue?.message).toContain("isLoop");
      expect(issue?.edgeId).toBeDefined();
    }
  });
});
