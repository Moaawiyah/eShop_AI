import { describe, expect, it, vi } from "vitest";

import { classifyFailure, failureMessage } from "./failure";
import { toProductSummary } from "./product";
import { assistantProduct, problem } from "./test-fixtures";
import { createJsonTransport } from "./transport";

describe("classifyFailure", () => {
  it("separates rate limit, expiry, validation and other failures", () => {
    expect(classifyFailure(problem(429, 12))).toEqual({
      kind: "rate_limited",
      retryAfterSeconds: 12,
    });
    expect(classifyFailure(problem(404)).kind).toBe("expired");
    expect(classifyFailure(problem(422)).kind).toBe("invalid");
    expect(classifyFailure(problem(500)).kind).toBe("failed");
    // SHOP-082: 409 `conversation_busy` and 503 `assistant_busy` are retryable "failed" states.
    expect(classifyFailure(problem(409)).kind).toBe("failed");
    expect(classifyFailure(problem(503)).kind).toBe("failed");
    expect(classifyFailure(new Error("boom")).kind).toBe("failed");
  });

  it("never exposes backend details in the message", () => {
    expect(failureMessage({ kind: "failed" })).not.toMatch(/500|Failed/);
  });
});

describe("toProductSummary", () => {
  it("maps live catalog fields for the storefront card", () => {
    const summary = toProductSummary(assistantProduct({ image_url: null }));
    expect(summary).toMatchObject({
      slug: "lumora-slate-14-laptop",
      price_cents: 129999,
      brand: { name: "Lumora" },
      rating: { average: 4.5, count: 6 },
      image: null,
    });
  });
});

describe("createJsonTransport", () => {
  it("posts the message and deletes by encoded id through the API client", async () => {
    const request = vi.fn().mockResolvedValue(undefined);
    const transport = createJsonTransport({ request });
    await transport.send({ conversationId: null, message: "hi" });
    expect(request).toHaveBeenCalledWith(
      "POST",
      "/api/v1/assistant/messages",
      expect.objectContaining({
        body: { conversation_id: null, message: "hi" },
      }),
    );
    await transport.reset("a/b");
    expect(request).toHaveBeenCalledWith(
      "DELETE",
      "/api/v1/assistant/conversations/a%2Fb",
    );
  });
});
