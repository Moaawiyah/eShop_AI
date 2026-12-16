// TEMPORARY (SHOP-068): mirrors the agreed SHOP-067 contract until its
// regenerated OpenAPI files are merged; then these become aliases of
// `components["schemas"]` exactly like `lib/api/models.ts` (ADR-0010).
export type AssistantMode =
  "assistant" | "keyword_fallback" | "refusal" | "no_match";
export type AssistantIntent =
  "recommend" | "compare" | "explain_spec" | "refuse" | "unknown";
export type FallbackReason =
  | "ai_disabled"
  | "provider_unavailable"
  | "budget_exhausted"
  | "timeout"
  | "invalid_output"
  | "rate_limited";

export type AssistantProduct = {
  product_id: number;
  slug: string;
  name: string;
  brand: string;
  category_slug: string;
  price_cents: number;
  list_price_cents: number | null;
  availability: "in_stock" | "low_stock" | "out_of_stock";
  image_url: string | null;
  rating_average: number | null;
  rating_count: number;
  reason: string | null;
};

export type AssistantComparisonRow = {
  key: string;
  name: string;
  unit: string | null;
  cells: (string | null)[];
  differs: boolean;
};

export type AssistantComparison = {
  slugs: string[];
  rows: AssistantComparisonRow[];
};

export type AssistantReply = {
  conversation_id: string;
  mode: AssistantMode;
  intent: AssistantIntent | null;
  message: string;
  products: AssistantProduct[];
  comparison: AssistantComparison | null;
  notice: string | null;
  fallback_reason: FallbackReason | null;
  budget_cents: number | null;
  suggestions: string[];
};

export type AssistantMessageRequest = {
  conversation_id: string | null;
  message: string;
};
