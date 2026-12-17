import { describe, expect, it } from "vitest";

import { StreamProtocolError } from "./sse";
import { parseStreamEvent } from "./stream-events";
import { assistantProduct, assistantReply } from "./test-fixtures";

const message = (event: string, data: unknown) => ({
  event,
  data: typeof data === "string" ? data : JSON.stringify(data),
});

describe("parseStreamEvent", () => {
  it("accepts every event of the contract", () => {
    const reply = assistantReply();
    const comparison = {
      slugs: ["a", "b"],
      rows: [
        {
          key: "ram",
          name: "RAM",
          unit: "GB",
          cells: ["8", null],
          differs: true,
        },
      ],
    };
    expect(parseStreamEvent(message("status", { stage: "writing" }))).toEqual({
      event: "status",
      data: { stage: "writing" },
    });
    expect(
      parseStreamEvent(message("products", { products: [assistantProduct()] }))
        ?.event,
    ).toBe("products");
    expect(parseStreamEvent(message("comparison", { comparison }))?.event).toBe(
      "comparison",
    );
    expect(parseStreamEvent(message("message", { text: "Hi" }))?.event).toBe(
      "message",
    );
    expect(
      parseStreamEvent(
        message("error", { code: "stream_timeout", message: "x" }),
      )?.event,
    ).toBe("error");
    expect(parseStreamEvent(message("done", reply))).toEqual({
      event: "done",
      data: reply,
    });
  });

  it("ignores event names it does not know, so the server can add events", () => {
    expect(parseStreamEvent(message("future", { a: 1 }))).toBeNull();
  });

  it.each([
    ["not JSON", message("status", "{oops")],
    ["an unknown stage", message("status", { stage: "hacking" })],
    ["a free-text stage", message("status", { stage: "Buy now at $1" })],
    ["no data object", message("status", "[1,2]")],
    ["a non-string text", message("message", { text: 5 })],
    ["products that are not a list", message("products", { products: "x" })],
    [
      "a product without a price",
      message("products", {
        products: [{ ...assistantProduct(), price_cents: "cheap" }],
      }),
    ],
    [
      "a product with an invented availability",
      message("products", {
        products: [{ ...assistantProduct(), availability: "12 left" }],
      }),
    ],
    [
      "a comparison without rows",
      message("comparison", { comparison: { slugs: ["a"] } }),
    ],
    ["an error without a code", message("error", { message: "x" })],
    ["a reply that is not an object", message("done", "[]")],
    [
      "a reply with an unknown mode",
      message("done", { ...assistantReply(), mode: "wild" }),
    ],
    [
      "a reply without products",
      message("done", { ...assistantReply(), products: undefined }),
    ],
    [
      "a reply with a number as message",
      message("done", { ...assistantReply(), message: 4 }),
    ],
  ])("rejects %s as a protocol error", (_name, input) => {
    expect(() => parseStreamEvent(input)).toThrow(StreamProtocolError);
  });
});
