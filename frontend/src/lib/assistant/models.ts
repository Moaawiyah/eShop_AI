import type { components } from "@/lib/api/schema";

/** Assistant models, aliased from the generated OpenAPI schema (ADR-0010). */
type Schemas = components["schemas"];

export type AssistantMessageRequest = Schemas["AssistantMessageRequest"];
export type AssistantReply = Schemas["AssistantReply"];
export type AssistantProduct = Schemas["AssistantProduct"];
export type AssistantComparison = Schemas["AssistantComparison"];
export type AssistantComparisonRow = Schemas["AssistantComparisonRow"];
export type AssistantMode = AssistantReply["mode"];
export type FallbackReason = NonNullable<AssistantReply["fallback_reason"]>;

export type StreamStage = Schemas["StatusData"]["stage"];
export type StreamEvent =
  | Schemas["StatusEvent"]
  | Schemas["ProductsEvent"]
  | Schemas["ComparisonEvent"]
  | Schemas["MessageEvent"]
  | Schemas["ErrorEvent"]
  | Schemas["DoneEvent"];

/**
 * What a streamed turn has delivered so far. Every part is server-validated
 * (cards and comparison after grounding, text sliced from the validated
 * reply); the final reply of `done` replaces it.
 */
export type StreamProgress = {
  stage: StreamStage | null;
  text: string;
  products: AssistantProduct[];
  comparison: AssistantComparison | null;
};

export const EMPTY_PROGRESS: StreamProgress = {
  stage: null,
  text: "",
  products: [],
  comparison: null,
};
