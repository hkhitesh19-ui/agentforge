"use client";

import { useState } from "react";

import { NODE_FIELDS, NODE_META, type FieldSpec } from "@/lib/builder/defaults";
import { useBuilder } from "@/lib/builder/store";
import type { BuilderNode } from "@/lib/builder/types";

const inputClass =
  "mt-1 w-full rounded-md border border-border bg-background px-2 py-1.5 text-xs outline-none focus:border-primary";

function JsonField({
  field,
  value,
  onCommit,
}: {
  field: FieldSpec;
  value: unknown;
  onCommit: (parsed: unknown) => void;
}) {
  const [text, setText] = useState(() => JSON.stringify(value ?? {}, null, 2));
  const [error, setError] = useState<string | null>(null);

  return (
    <div>
      <label className="text-[11px] text-muted-foreground" htmlFor={`field-${field.key}`}>
        {field.label}
      </label>
      <textarea
        id={`field-${field.key}`}
        value={text}
        rows={4}
        onChange={(event) => setText(event.target.value)}
        onBlur={() => {
          try {
            const parsed: unknown = JSON.parse(text);
            setError(null);
            onCommit(parsed);
          } catch {
            setError("Not valid JSON. Nothing was saved.");
          }
        }}
        className={`${inputClass} font-mono`}
      />
      {error ? <p className="mt-1 text-[10px] text-red-300">{error}</p> : null}
      {field.help ? (
        <p className="mt-1 text-[10px] text-muted-foreground">{field.help}</p>
      ) : null}
    </div>
  );
}

function NodeForm({ node }: { node: BuilderNode }) {
  const updateNodeConfig = useBuilder((state) => state.updateNodeConfig);
  const updateNodeLabel = useBuilder((state) => state.updateNodeLabel);
  const removeNode = useBuilder((state) => state.removeNode);
  const meta = NODE_META[node.type];

  function setField(key: string, value: unknown) {
    updateNodeConfig(node.id, { [key]: value });
  }

  return (
    <div className="space-y-3">
      <div>
        <h2 className="text-sm font-medium">{meta.label} node</h2>
        <p className="mt-1 text-[11px] text-muted-foreground">{meta.description}</p>
        <p className="mt-1 font-mono text-[10px] text-muted-foreground/70">id: {node.id}</p>
      </div>

      {meta.executable ? null : (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-200">
          This node type validates and saves, but the compiler rejects it. It will become executable
          in a later phase.
        </p>
      )}

      <div>
        <label className="text-[11px] text-muted-foreground" htmlFor="node-label">
          Label
        </label>
        <input
          id="node-label"
          value={node.label ?? ""}
          onChange={(event) => updateNodeLabel(node.id, event.target.value)}
          className={inputClass}
        />
      </div>

      {NODE_FIELDS[node.type].map((field) => {
        const raw = node.config[field.key];

        if (field.kind === "json") {
          return (
            <JsonField
              key={`${node.id}-${field.key}`}
              field={field}
              value={raw}
              onCommit={(parsed) => setField(field.key, parsed)}
            />
          );
        }

        if (field.kind === "textarea") {
          return (
            <div key={field.key}>
              <label className="text-[11px] text-muted-foreground" htmlFor={`field-${field.key}`}>
                {field.label}
              </label>
              <textarea
                id={`field-${field.key}`}
                value={typeof raw === "string" ? raw : ""}
                rows={4}
                onChange={(event) => setField(field.key, event.target.value)}
                className={inputClass}
              />
              {field.help ? (
                <p className="mt-1 text-[10px] text-muted-foreground">{field.help}</p>
              ) : null}
            </div>
          );
        }

        if (field.kind === "select") {
          return (
            <div key={field.key}>
              <label className="text-[11px] text-muted-foreground" htmlFor={`field-${field.key}`}>
                {field.label}
              </label>
              <select
                id={`field-${field.key}`}
                value={typeof raw === "string" ? raw : ""}
                onChange={(event) => setField(field.key, event.target.value)}
                className={inputClass}
              >
                {(field.options ?? []).map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            </div>
          );
        }

        if (field.kind === "number") {
          return (
            <div key={field.key}>
              <label className="text-[11px] text-muted-foreground" htmlFor={`field-${field.key}`}>
                {field.label}
              </label>
              <input
                id={`field-${field.key}`}
                type="number"
                value={typeof raw === "number" ? raw : ""}
                onChange={(event) => {
                  const next = event.target.value === "" ? undefined : Number(event.target.value);
                  if (next === undefined || Number.isFinite(next)) setField(field.key, next);
                }}
                className={inputClass}
              />
              {field.help ? (
                <p className="mt-1 text-[10px] text-muted-foreground">{field.help}</p>
              ) : null}
            </div>
          );
        }

        if (field.kind === "list") {
          return (
            <div key={field.key}>
              <label className="text-[11px] text-muted-foreground" htmlFor={`field-${field.key}`}>
                {field.label}
              </label>
              <input
                id={`field-${field.key}`}
                value={Array.isArray(raw) ? raw.join(", ") : ""}
                placeholder={field.placeholder}
                onChange={(event) => {
                  const items = event.target.value
                    .split(",")
                    .map((item) => item.trim())
                    .filter(Boolean);
                  setField(field.key, items);
                }}
                className={inputClass}
              />
              {field.help ? (
                <p className="mt-1 text-[10px] text-muted-foreground">{field.help}</p>
              ) : null}
            </div>
          );
        }

        return (
          <div key={field.key}>
            <label className="text-[11px] text-muted-foreground" htmlFor={`field-${field.key}`}>
              {field.label}
            </label>
            <input
              id={`field-${field.key}`}
              value={typeof raw === "string" ? raw : ""}
              placeholder={field.placeholder}
              onChange={(event) => setField(field.key, event.target.value)}
              className={inputClass}
            />
            {field.help ? (
              <p className="mt-1 text-[10px] text-muted-foreground">{field.help}</p>
            ) : null}
          </div>
        );
      })}

      <button
        type="button"
        onClick={() => removeNode(node.id)}
        className="w-full rounded-md border border-red-500/40 px-2 py-1.5 text-[11px] text-red-300 hover:bg-red-500/10"
      >
        Delete node
      </button>
    </div>
  );
}

function SettingsForm() {
  const graph = useBuilder((state) => state.graph);
  const rename = useBuilder((state) => state.rename);
  const updateSettings = useBuilder((state) => state.updateSettings);

  return (
    <div className="space-y-3">
      <div>
        <h2 className="text-sm font-medium">Workflow settings</h2>
        <p className="mt-1 text-[11px] text-muted-foreground">
          Select a node to edit it. With nothing selected, you edit the workflow itself.
        </p>
      </div>

      <div>
        <label className="text-[11px] text-muted-foreground" htmlFor="graph-name">
          Name
        </label>
        <input
          id="graph-name"
          value={graph.name}
          onChange={(event) => rename(event.target.value)}
          className={inputClass}
        />
      </div>

      <div>
        <label className="text-[11px] text-muted-foreground" htmlFor="max-steps">
          Max steps
        </label>
        <input
          id="max-steps"
          type="number"
          min={1}
          max={100}
          value={graph.settings.maxSteps}
          onChange={(event) => {
            const value = Number(event.target.value);
            if (Number.isInteger(value) && value >= 1) updateSettings({ maxSteps: value });
          }}
          className={inputClass}
        />
      </div>

      <div>
        <label className="text-[11px] text-muted-foreground" htmlFor="timeout-ms">
          Timeout (ms)
        </label>
        <input
          id="timeout-ms"
          type="number"
          min={1000}
          step={1000}
          value={graph.settings.timeoutMs}
          onChange={(event) => {
            const value = Number(event.target.value);
            if (Number.isInteger(value) && value >= 1000) updateSettings({ timeoutMs: value });
          }}
          className={inputClass}
        />
      </div>

      <div>
        <label className="text-[11px] text-muted-foreground" htmlFor="max-iterations">
          Max iterations (loops)
        </label>
        <input
          id="max-iterations"
          type="number"
          min={1}
          max={50}
          value={graph.settings.maxIterations ?? ""}
          onChange={(event) => {
            const value = event.target.value === "" ? undefined : Number(event.target.value);
            if (value === undefined || (Number.isInteger(value) && value >= 1)) {
              updateSettings({ maxIterations: value });
            }
          }}
          className={inputClass}
        />
        <p className="mt-1 text-[10px] text-muted-foreground">
          Required before a loop edge can be added. The worker enforces it.
        </p>
      </div>
    </div>
  );
}

export function ConfigPanel() {
  const graph = useBuilder((state) => state.graph);
  const selectedNodeId = useBuilder((state) => state.selectedNodeId);
  const node = graph.nodes.find((item) => item.id === selectedNodeId) ?? null;

  return (
    <aside className="rounded-xl border border-border bg-card/60 p-4">
      {node ? <NodeForm node={node} /> : <SettingsForm />}
    </aside>
  );
}
