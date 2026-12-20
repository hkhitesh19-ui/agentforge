"use client";

import "@xyflow/react/dist/style.css";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type NodeChange,
  type NodeTypes,
} from "@xyflow/react";

import { ConfigPanel } from "@/components/builder/config-panel";
import { GraphNode, type GraphFlowNode } from "@/components/builder/graph-node";
import { JsonPanel } from "@/components/builder/json-panel";
import { NodePalette } from "@/components/builder/palette";
import { RunPanel } from "@/components/builder/run-panel";
import { ALL_NODE_TYPES, NODE_META } from "@/lib/builder/defaults";
import { loadGraph, saveGraph } from "@/lib/builder/storage";
import { useBuilder } from "@/lib/builder/store";

const nodeTypes = Object.fromEntries(
  ALL_NODE_TYPES.map((type) => [type, GraphNode]),
) as NodeTypes;

const buttonClass =
  "rounded-md border border-border px-3 py-1.5 text-xs transition-colors hover:border-primary disabled:cursor-not-allowed disabled:opacity-40";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
const WORKFLOW_KEY = "agentforge.workflowId";

export default function BuilderPage() {
  const graph = useBuilder((state) => state.graph);
  const selectedNodeId = useBuilder((state) => state.selectedNodeId);
  const past = useBuilder((state) => state.past);
  const future = useBuilder((state) => state.future);
  const notice = useBuilder((state) => state.notice);
  const savedAt = useBuilder((state) => state.savedAt);
  const moveNode = useBuilder((state) => state.moveNode);
  const selectNode = useBuilder((state) => state.selectNode);
  const removeNode = useBuilder((state) => state.removeNode);
  const removeEdge = useBuilder((state) => state.removeEdge);
  const connect = useBuilder((state) => state.connect);
  const undo = useBuilder((state) => state.undo);
  const redo = useBuilder((state) => state.redo);
  const newGraph = useBuilder((state) => state.newGraph);
  const replaceGraph = useBuilder((state) => state.replaceGraph);
  const markSaved = useBuilder((state) => state.markSaved);
  const dismissNotice = useBuilder((state) => state.dismissNotice);

  const [allowLoop, setAllowLoop] = useState(false);
  const [showJson, setShowJson] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [workflowId, setWorkflowId] = useState<string | null>(null);

  useEffect(() => {
    setWorkflowId(window.localStorage.getItem(WORKFLOW_KEY));
    setMounted(true);
  }, []);

  const flowNodes = useMemo<GraphFlowNode[]>(
    () =>
      graph.nodes.map((node) => ({
        id: node.id,
        type: node.type,
        position: node.position,
        data: {
          nodeType: node.type,
          label: node.label ?? NODE_META[node.type].label,
        },
        selected: node.id === selectedNodeId,
      })),
    [graph.nodes, selectedNodeId],
  );

  const flowEdges = useMemo<Edge[]>(
    () =>
      graph.edges.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        sourceHandle: edge.sourceHandle,
        label: edge.label ?? (edge.isLoop ? "loop" : undefined),
        animated: edge.isLoop,
        markerEnd: { type: MarkerType.ArrowClosed },
        style: edge.isLoop ? { stroke: "#f59e0b" } : undefined,
      })),
    [graph.edges],
  );

  const onNodesChange = useCallback(
    (changes: NodeChange<GraphFlowNode>[]) => {
      for (const change of changes) {
        if (change.type === "position" && change.position) {
          moveNode(change.id, change.position, { commit: change.dragging === false });
        } else if (change.type === "select") {
          selectNode(change.selected ? change.id : null);
        } else if (change.type === "remove") {
          removeNode(change.id);
        }
      }
    },
    [moveNode, removeNode, selectNode],
  );

  const onEdgesChange = useCallback(
    (changes: EdgeChange[]) => {
      for (const change of changes) {
        if (change.type === "remove") removeEdge(change.id);
      }
    },
    [removeEdge],
  );

  const onConnect = useCallback(
    (connection: Connection) => {
      connect(
        {
          source: connection.source,
          target: connection.target,
          sourceHandle: connection.sourceHandle,
        },
        { allowLoop },
      );
    },
    [allowLoop, connect],
  );

  function handleSave() {
    const result = saveGraph(window.localStorage, graph);
    if (!result) {
      setMessage("Could not save to browser storage.");
      return;
    }
    markSaved(result.savedAt);
    setMessage("Saved in this browser.");
  }

  async function handleServerSave() {
    const body = JSON.stringify({ name: graph.name, graph });
    try {
      let response = await fetch(
        workflowId ? `${API_BASE}/api/v1/workflows/${workflowId}` : `${API_BASE}/api/v1/workflows`,
        {
          method: workflowId ? "PUT" : "POST",
          headers: { "content-type": "application/json" },
          body,
        },
      );
      if (response.status === 404 && workflowId) {
        window.localStorage.removeItem(WORKFLOW_KEY);
        setWorkflowId(null);
        response = await fetch(`${API_BASE}/api/v1/workflows`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body,
        });
      }
      const payload = (await response.json().catch(() => null)) as
        | { id?: string; detail?: { message?: string } }
        | null;
      if (!response.ok) {
        setMessage(payload?.detail?.message ?? `Server save failed with HTTP ${response.status}.`);
        return;
      }
      const id = payload?.id ?? workflowId;
      if (id) {
        window.localStorage.setItem(WORKFLOW_KEY, id);
        setWorkflowId(id);
      }
      setMessage(`Saved to server as workflow ${id?.slice(0, 8)}.`);
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }

  async function handlePublish() {
    if (!workflowId) {
      setMessage("Save to the server before publishing.");
      return;
    }
    try {
      const response = await fetch(`${API_BASE}/api/v1/workflows/${workflowId}/publish`, {
        method: "POST",
      });
      const payload = (await response.json().catch(() => null)) as
        | { version?: number; created?: boolean; detail?: { message?: string } }
        | null;
      if (!response.ok) {
        setMessage(payload?.detail?.message ?? `Publish failed with HTTP ${response.status}.`);
        return;
      }
      setMessage(
        payload?.created
          ? `Published version ${payload?.version}.`
          : `Draft matches published version ${payload?.version}; nothing new to publish.`,
      );
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }

  function handleLoad() {
    const result = loadGraph(window.localStorage);
    if (!result.graph) {
      setMessage(result.error ?? "Could not load.");
      return;
    }
    replaceGraph(result.graph);
    markSaved(result.savedAt ?? null);
    setMessage("Loaded the saved graph.");
  }

  return (
    <main className="container max-w-[1500px] py-8">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-5">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">Workflow builder</h1>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          <Link href="/chat" className="hover:text-foreground">
            Chat
          </Link>
          <Link href="/workflows" className="hover:text-foreground">
            Workflows
          </Link>
          <span>
            {workflowId
              ? `server ${workflowId.slice(0, 8)}`
              : savedAt
                ? `saved ${new Date(savedAt).toLocaleTimeString()}`
                : "not saved locally"}
          </span>
        </div>
      </header>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" className={buttonClass} onClick={newGraph}>
          New
        </button>
        <button type="button" className={buttonClass} onClick={undo} disabled={past.length === 0}>
          Undo
        </button>
        <button type="button" className={buttonClass} onClick={redo} disabled={future.length === 0}>
          Redo
        </button>
        <button type="button" className={buttonClass} onClick={handleSave}>
          Save
        </button>
        <button type="button" className={buttonClass} onClick={handleLoad}>
          Load
        </button>
        <button type="button" className={buttonClass} onClick={handleServerSave}>
          {workflowId ? "Update on server" : "Save to server"}
        </button>
        <button type="button" className={buttonClass} onClick={handlePublish}>
          Publish
        </button>
        <button
          type="button"
          className={buttonClass}
          onClick={() => setShowJson((value) => !value)}
        >
          {showJson ? "Hide JSON" : "JSON"}
        </button>
        <label className="ml-2 flex items-center gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={allowLoop}
            onChange={(event) => setAllowLoop(event.target.checked)}
          />
          Allow loop edges (max {graph.settings.maxIterations ?? "unset"} iterations)
        </label>
      </div>

      {notice ? (
        <div className="mt-3 flex items-start gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
          <span className="flex-1">{notice}</span>
          <button type="button" onClick={dismissNotice} className="text-amber-100 hover:underline">
            dismiss
          </button>
        </div>
      ) : null}
      {message ? (
        <p className="mt-3 rounded-lg border border-border bg-card/60 p-3 text-xs text-muted-foreground">
          {message}
        </p>
      ) : null}

      <div className="mt-4 grid gap-4 xl:grid-cols-[220px_minmax(0,1fr)_340px]">
        <NodePalette />

        <div className="h-[580px] overflow-hidden rounded-xl border border-border bg-card/40">
          {mounted ? (
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              nodeTypes={nodeTypes}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={(_, node) => selectNode(node.id)}
              onPaneClick={() => selectNode(null)}
              fitView
              minZoom={0.3}
              maxZoom={1.6}
            >
              <Background gap={20} size={1} />
              <Controls />
              <MiniMap pannable zoomable className="!bg-card" />
            </ReactFlow>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-muted-foreground">
              Loading canvas...
            </div>
          )}
        </div>

        <div className="space-y-4">
          <ConfigPanel />
          <RunPanel />
        </div>
      </div>

      <JsonPanel open={showJson} />
    </main>
  );
}
