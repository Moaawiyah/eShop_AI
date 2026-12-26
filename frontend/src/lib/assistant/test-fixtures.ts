/** Typed fixtures for assistant tests. */
import { vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import type { AssistantProduct, AssistantReply } from "./models";
import type { AssistantTransport } from "./transport";

export function assistantProduct(
  overrides: Partial<AssistantProduct> = {},
): AssistantProduct {
  return {
    product_id: 1,
    slug: "lumora-slate-14-laptop",
    name: "Lumora Slate 14 Laptop",
    brand: "Lumora",
    category_slug: "laptops",
    price_cents: 129999,
    list_price_cents: null,
    availability: "in_stock",
    image_url: "/demo/placeholders/laptops-computers.svg",
    rating_average: 4.5,
    rating_count: 6,
    reason: "Fast storage and a colour-accurate display for editing.",
    ...overrides,
  };
}

export function assistantReply(
  overrides: Partial<AssistantReply> = {},
): AssistantReply {
  return {
    conversation_id: "c-1",
    mode: "assistant",
    intent: "recommend",
    message: "Here are two laptops that suit video editing.",
    products: [
      assistantProduct(),
      assistantProduct({
        product_id: 2,
        slug: "vexel-strider-15-laptop",
        name: "Vexel Strider 15 Laptop",
        brand: "Vexel",
        price_cents: 139900,
        reason: null,
      }),
    ],
    comparison: null,
    notice: null,
    fallback_reason: null,
    budget_cents: null,
    min_budget_cents: null,
    suggestions: [],
    ...overrides,
  };
}

export function problem(status: number, retryAfterSeconds?: number): ApiError {
  return new ApiError({
    status,
    code: "http_error",
    title: "Failed",
    detail: "Failed",
    retryAfterSeconds,
  });
}

export function fakeTransport(
  ...results: (AssistantReply | Error)[]
): AssistantTransport & {
  send: ReturnType<typeof vi.fn>;
  reset: ReturnType<typeof vi.fn>;
} {
  const send = vi.fn();
  for (const result of results) {
    if (result instanceof Error) send.mockRejectedValueOnce(result);
    else send.mockResolvedValueOnce(result);
  }
  return { send, reset: vi.fn().mockResolvedValue(undefined) };
}
