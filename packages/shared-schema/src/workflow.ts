import { z } from "zod";

/**
 * Bump this when the workflow JSON shape changes in a way that older stored
 * graphs cannot be read as-is. Stored workflows keep the version they were
 * saved with so a migration path can be added later.
 */
export const WORKFLOW_SCHEMA_VERSION = "1" as const;

export const NODE_TYPES = [
  "start",
  "llm",
  "tool",
  "condition",
  "memory",
  "human_approval",
  "sub_agent",
  "end",
] as const;

export type NodeType = (typeof NODE_TYPES)[number];

export const GRAPH_ISSUE_CODES = [
  "DUPLICATE_NODE_ID",
  "MISSING_START",
  "MULTIPLE_START",
  "MISSING_END",
  "DUPLICATE_EDGE_ID",
  "EDGE_UNKNOWN_NODE",
  "SELF_LOOP",
  "START_HAS_INCOMING",
  "END_HAS_OUTGOING",
  "UNREACHABLE_NODE",
  "UNEXPECTED_CYCLE",
  "LOOP_LIMIT_REQUIRED",
  "LOOP_EDGE_OUTSIDE_CYCLE",
] as const;

export type GraphIssueCode = (typeof GRAPH_ISSUE_CODES)[number];

const ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;

export const nodeIdSchema = z
  .string()
  .regex(
    ID_PATTERN,
    "IDs must start with a letter or digit and use only letters, digits, '-' or '_' (max 128 chars).",
  );

export const toolNameSchema = z
  .string()
  .min(1)
  .max(120)
  .regex(
    /^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$/,
    "Tool names must start with a letter or digit and use only letters, digits, '.', '-' or '_'.",
  );

const positionSchema = z
  .object({
    x: z.number().finite(),
    y: z.number().finite(),
  })
  .strict();

export const startConfigSchema = z
  .object({
    inputExample: z.record(z.unknown()).optional(),
    inputSchema: z.record(z.unknown()).optional(),
  })
  .strict();

export const llmConfigSchema = z
  .object({
    model: z.string().min(1).max(120).optional(),
    systemPrompt: z.string().max(20_000).optional(),
    temperature: z.number().min(0).max(2).optional(),
    maxTokens: z.number().int().min(1).max(100_000).optional(),
    tools: z.array(toolNameSchema).max(50).optional(),
  })
  .strict();

export const toolConfigSchema = z
  .object({
    toolName: toolNameSchema,
    arguments: z.record(z.unknown()).optional(),
  })
  .strict();

export const conditionConfigSchema = z
  .object({
    expression: z.string().min(1).max(2_000),
  })
  .strict();

export const memoryConfigSchema = z
  .object({
    strategy: z.enum(["session", "vector"]).default("session"),
    namespace: z.string().min(1).max(120).optional(),
  })
  .strict();

export const humanApprovalConfigSchema = z
  .object({
    prompt: z.string().min(1).max(2_000),
    timeoutMs: z.number().int().min(1_000).max(86_400_000).optional(),
  })
  .strict();

export const subAgentConfigSchema = z
  .object({
    workflowId: nodeIdSchema.optional(),
    instructions: z.string().max(20_000).optional(),
    maxSteps: z.number().int().min(1).max(100).optional(),
  })
  .strict();

export const endConfigSchema = z
  .object({
    outputKey: z.string().min(1).max(120).optional(),
  })
  .strict();

const nodeBase = {
  id: nodeIdSchema,
  label: z.string().min(1).max(200).optional(),
  position: positionSchema.optional(),
};

export const startNodeSchema = z
  .object({
    type: z.literal("start"),
    ...nodeBase,
    config: startConfigSchema.default({}),
  })
  .strict();

export const llmNodeSchema = z
  .object({
    type: z.literal("llm"),
    ...nodeBase,
    config: llmConfigSchema.default({}),
  })
  .strict();

export const toolNodeSchema = z
  .object({
    type: z.literal("tool"),
    ...nodeBase,
    config: toolConfigSchema,
  })
  .strict();

export const conditionNodeSchema = z
  .object({
    type: z.literal("condition"),
    ...nodeBase,
    config: conditionConfigSchema,
  })
  .strict();

export const memoryNodeSchema = z
  .object({
    type: z.literal("memory"),
    ...nodeBase,
    config: memoryConfigSchema.default({}),
  })
  .strict();

export const humanApprovalNodeSchema = z
  .object({
    type: z.literal("human_approval"),
    ...nodeBase,
    config: humanApprovalConfigSchema,
  })
  .strict();

export const subAgentNodeSchema = z
  .object({
    type: z.literal("sub_agent"),
    ...nodeBase,
    config: subAgentConfigSchema.default({}),
  })
  .strict();

export const endNodeSchema = z
  .object({
    type: z.literal("end"),
    ...nodeBase,
    config: endConfigSchema.default({}),
  })
  .strict();

export const workflowNodeSchema = z.discriminatedUnion("type", [
  startNodeSchema,
  llmNodeSchema,
  toolNodeSchema,
  conditionNodeSchema,
  memoryNodeSchema,
  humanApprovalNodeSchema,
  subAgentNodeSchema,
  endNodeSchema,
]);

export const workflowEdgeSchema = z
  .object({
    id: nodeIdSchema,
    source: nodeIdSchema,
    target: nodeIdSchema,
    sourceHandle: z.string().min(1).max(64).optional(),
    targetHandle: z.string().min(1).max(64).optional(),
    label: z.string().min(1).max(200).optional(),
    isLoop: z.boolean().default(false),
  })
  .strict();

export const workflowSettingsSchema = z
  .object({
    maxSteps: z.number().int().min(1).max(100).default(20),
    timeoutMs: z.number().int().min(1_000).max(600_000).default(60_000),
    maxIterations: z.number().int().min(1).max(50).optional(),
  })
  .strict();

export const workflowGraphSchema = z
  .object({
    schemaVersion: z.literal(WORKFLOW_SCHEMA_VERSION),
    name: z.string().min(1).max(200),
    description: z.string().max(2_000).optional(),
    nodes: z.array(workflowNodeSchema).min(1).max(200),
    edges: z.array(workflowEdgeSchema).max(500).default([]),
    settings: workflowSettingsSchema.default({}),
  })
  .strict();

export type StartConfig = z.infer<typeof startConfigSchema>;
export type LlmConfig = z.infer<typeof llmConfigSchema>;
export type ToolConfig = z.infer<typeof toolConfigSchema>;
export type ConditionConfig = z.infer<typeof conditionConfigSchema>;
export type MemoryConfig = z.infer<typeof memoryConfigSchema>;
export type HumanApprovalConfig = z.infer<typeof humanApprovalConfigSchema>;
export type SubAgentConfig = z.infer<typeof subAgentConfigSchema>;
export type EndConfig = z.infer<typeof endConfigSchema>;

export type WorkflowNode = z.infer<typeof workflowNodeSchema>;
export type WorkflowEdge = z.infer<typeof workflowEdgeSchema>;
export type WorkflowSettings = z.infer<typeof workflowSettingsSchema>;
export type WorkflowGraph = z.infer<typeof workflowGraphSchema>;
