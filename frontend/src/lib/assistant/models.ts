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
