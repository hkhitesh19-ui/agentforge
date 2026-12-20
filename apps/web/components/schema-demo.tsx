"use client";

import { validateWorkflowGraph, type WorkflowIssue } from "@agentforge/shared-schema";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { sampleWorkflow, sampleWorkflowWithCycle } from "@/lib/sample-workflow";

interface Outcome {
  title: string;
  ok: boolean;
  issues: WorkflowIssue[];
}

export function SchemaDemo() {
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  function run(title: string, input: unknown) {
    const result = validateWorkflowGraph(input);
    setOutcome({ title, ok: result.ok, issues: result.ok ? [] : result.issues });
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-3">
        <Button onClick={() => run("Sample workflow", sampleWorkflow)}>
          Validate sample workflow
        </Button>
        <Button variant="outline" onClick={() => run("Broken variant", sampleWorkflowWithCycle)}>
          Validate a broken variant
        </Button>
      </div>

      {outcome === null ? (
        <p className="text-sm text-muted-foreground">
          Runs the shared Zod validator in your browser - the same contract the API enforces.
        </p>
      ) : (
        <div
          className={
            outcome.ok
              ? "rounded-lg border border-emerald-500/40 bg-emerald-500/5 p-4"
              : "rounded-lg border border-amber-500/40 bg-amber-500/5 p-4"
          }
        >
          <p className="text-sm font-medium">
            {outcome.title}: {outcome.ok ? "valid" : `${outcome.issues.length} issue(s) found`}
          </p>
          {outcome.ok ? (
            <p className="mt-1 text-sm text-muted-foreground">
              Accepted. Defaults were applied (maxSteps 20, timeoutMs 60000, isLoop false).
            </p>
          ) : (
            <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
              {outcome.issues.map((issue, index) => (
                <li key={`${issue.code}-${index}`}>
                  <code className="text-foreground">{issue.code}</code> {issue.message}
                  {issue.nodeId ? ` (node: ${issue.nodeId})` : ""}
                  {issue.edgeId ? ` (edge: ${issue.edgeId})` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
