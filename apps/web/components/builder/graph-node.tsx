"use client";

import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";

import type { NodeType } from "@agentforge/shared-schema";

import { NODE_META } from "@/lib/builder/defaults";

export interface GraphNodeData extends Record<string, unknown> {
  nodeType: NodeType;
  label: string;
}

export type GraphFlowNode = Node<GraphNodeData>;

export function GraphNode({ data, selected }: NodeProps<GraphFlowNode>) {
  const meta = NODE_META[data.nodeType];
  const isCondition = data.nodeType === "condition";

  return (
    <div
      className={`relative min-w-[150px] rounded-lg border bg-card px-3 py-2 text-xs shadow-sm ${
        selected ? "border-primary ring-1 ring-primary" : "border-border"
      }`}
      data-node-type={data.nodeType}
    >
      {data.nodeType !== "start" ? <Handle type="target" position={Position.Left} /> : null}

      <div className="font-medium">{data.label}</div>
      <div className="mt-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">
        {meta.label}
        {meta.executable ? "" : " · planned"}
      </div>

      {isCondition ? (
        <>
          <Handle id="true" type="source" position={Position.Right} style={{ top: "35%" }} />
          <Handle id="false" type="source" position={Position.Right} style={{ top: "70%" }} />
          <span className="absolute -right-2 top-[22%] text-[9px] font-semibold text-emerald-400">
            T
          </span>
          <span className="absolute -right-2 top-[58%] text-[9px] font-semibold text-red-400">
            F
          </span>
        </>
      ) : data.nodeType !== "end" ? (
        <Handle type="source" position={Position.Right} />
      ) : null}
    </div>
  );
}
