"use client";

import { useState } from "react";

import { useBuilder } from "@/lib/builder/store";

export function JsonPanel({ open }: { open: boolean }) {
  const graph = useBuilder((state) => state.graph);
  const importJson = useBuilder((state) => state.importJson);
  const [text, setText] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  if (!open) {
    return null;
  }

  return (
    <section className="mt-4 rounded-xl border border-border bg-card/60 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-medium">JSON import / export</h2>
        <button
          type="button"
          onClick={() => {
            setText(JSON.stringify(graph, null, 2));
            setMessage("Loaded the current graph.");
          }}
          className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-primary"
        >
          Load current
        </button>
        <button
          type="button"
          onClick={() => {
            const result = importJson(text);
            setMessage(result.ok ? "Imported." : "Import failed; see issues.");
          }}
          className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-primary"
        >
          Import
        </button>
        <button
          type="button"
          onClick={() => {
            void navigator.clipboard?.writeText(text || JSON.stringify(graph, null, 2));
            setMessage("Copied to the clipboard.");
          }}
          className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-primary"
        >
          Copy
        </button>
        <button
          type="button"
          onClick={() => {
            const blob = new Blob([JSON.stringify(graph, null, 2)], {
              type: "application/json",
            });
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = "agentforge-workflow.json";
            link.click();
            URL.revokeObjectURL(url);
          }}
          className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-primary"
        >
          Download
        </button>
      </div>

      <textarea
        value={text}
        onChange={(event) => setText(event.target.value)}
        rows={10}
        spellCheck={false}
        placeholder="Paste a workflow document here."
        className="mt-3 w-full rounded-md border border-border bg-background p-2 font-mono text-[11px] outline-none focus:border-primary"
      />
      {message ? <p className="mt-1 text-[11px] text-muted-foreground">{message}</p> : null}
      <p className="mt-1 text-[10px] text-muted-foreground">
        Import validates the document with the same contract the API uses. Invalid documents are
        rejected with typed issues.
      </p>
    </section>
  );
}
