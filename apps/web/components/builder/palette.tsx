"use client";

import { ALL_NODE_TYPES, NODE_META } from "@/lib/builder/defaults";
import { useBuilder } from "@/lib/builder/store";

export function NodePalette() {
  const addNode = useBuilder((state) => state.addNode);

  return (
    <aside className="rounded-xl border border-border bg-card/60 p-3">
      <h2 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
        Node palette
      </h2>
      <div className="mt-3 space-y-2">
        {ALL_NODE_TYPES.map((type) => {
          const meta = NODE_META[type];
          return (
            <button
              key={type}
              type="button"
              onClick={() => addNode(type)}
              className="w-full rounded-lg border border-border px-3 py-2 text-left text-xs transition-colors hover:border-primary"
            >
              <span className="flex items-center justify-between gap-2">
                <span className="font-medium">{meta.label}</span>
                {meta.executable ? null : (
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                    planned
                  </span>
                )}
              </span>
              <span className="mt-1 block text-[11px] leading-snug text-muted-foreground">
                {meta.description}
              </span>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
