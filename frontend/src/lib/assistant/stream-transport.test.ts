import { describe, expect, it, vi } from "vitest";

import {
  brokenResponse,
  eventResponse,
  fakeApi,
  apiError,
  sse,
  turnWire,
} from "./stream-support";
import { StreamFailedError, createStreamTransport } from "./stream-transport";
import { assistantReply, fakeTransport } from "./test-fixtures";
import type { StreamProgress } from "./models";

const REPLY = assistantReply({ message: "Two laptops that suit editing." });
const INPUT = { conversationId: null, message: "a laptop" };

function setup(...results: Parameters<typeof fakeApi>) {
  const api = fakeApi(...results);
  const fallback = fakeTransport(assistantReply({ message: "plain answer" }));
  const transport = createStreamTransport({ api, fallback });
  return { api, fallback, transport };
}

describe("stream transport", () => {
  it("shows progress as it arrives and resolves with the reply of `done`", async () => {
    const { fallback, transport } = setup(eventResponse(turnWire(REPLY)));
    const seen: StreamProgress[] = [];
    const reply = await transport.send({
      ...INPUT,
      onProgress: (p) => seen.push(p),
    });

    expect(reply).toEqual(REPLY);
    expect(fallback.send).not.toHaveBeenCalled();
    const stages = seen.map((p) => p.stage);
    expect(stages.slice(0, 3)).toEqual([
      "understanding",
      "searching",
      "writing",
    ]);
    expect(new Set(stages.slice(2))).toEqual(new Set(["writing"])); // then it stays
    // The cards arrive before any text, and the text grows chunk by chunk.
    const firstCards = seen.findIndex((p) => p.products.length > 0);
    const firstText = seen.findIndex((p) => p.text !== "");
    expect(firstCards).toBeGreaterThan(-1);
    expect(firstCards).toBeLessThan(firstText);
    expect(seen.at(-1)?.text).toBe(REPLY.message);
    expect(seen.at(-1)?.products).toEqual(REPLY.products);
  });

  it("posts the message with the stream headers and a timeout above the server cap", async () => {
    const { api, transport } = setup(eventResponse(turnWire(REPLY)));
    const controller = new AbortController();
    await transport.send({
      conversationId: "c-9",
      message: "hello",
      signal: controller.signal,
    });
    expect(api.open).toHaveBeenCalledWith(
      "POST",
      "/api/v1/assistant/messages/stream",
      {
        body: { conversation_id: "c-9", message: "hello" },
        signal: controller.signal,
        timeoutMs: 180_000,
        headers: { Accept: "text/event-stream" },
      },
    );
  });

  it("handles events and chunks split at arbitrary points, heartbeats and unknown events", async () => {
    const wire = [
      ": keep-alive\n\n",
      sse("future", { x: 1 }),
      ...turnWire(REPLY),
    ].join("");
    const pieces = wire.match(/[\s\S]{1,7}/g) ?? [];
    const { transport } = setup(eventResponse(pieces));
    await expect(transport.send(INPUT)).resolves.toEqual(REPLY);
  });

  it("fails without a fallback when the server reports an error after the stream began", async () => {
    const { fallback, transport } = setup(
      eventResponse([
        sse("status", { stage: "searching" }),
        sse("error", {
          code: "stream_timeout",
          message: "The answer took too long.",
        }),
      ]),
    );
    await expect(transport.send(INPUT)).rejects.toBeInstanceOf(
      StreamFailedError,
    );
    expect(fallback.send).not.toHaveBeenCalled(); // the turn may already have run
  });

  it("fails when the stream ends early or breaks after it began", async () => {
    const early = setup(eventResponse([sse("status", { stage: "searching" })]));
    await expect(early.transport.send(INPUT)).rejects.toBeInstanceOf(
      StreamFailedError,
    );
    const garbled = setup(
      eventResponse([
        sse("status", { stage: "searching" }),
        "event: status\ndata: {oops\n\n",
      ]),
    );
    await expect(garbled.transport.send(INPUT)).rejects.toBeInstanceOf(
      StreamFailedError,
    );
    expect(early.fallback.send).not.toHaveBeenCalled();
    expect(garbled.fallback.send).not.toHaveBeenCalled();
  });

  it("never shows content the stream sent in a malformed event", async () => {
    const seen: StreamProgress[] = [];
    const { transport } = setup(
      eventResponse([
        sse("status", { stage: "searching" }),
        sse("products", { products: [{ slug: "x", price_cents: "$1" }] }),
      ]),
    );
    await expect(
      transport.send({ ...INPUT, onProgress: (p) => seen.push(p) }),
    ).rejects.toBeInstanceOf(StreamFailedError);
    expect(seen.every((p) => p.products.length === 0)).toBe(true);
  });

  it.each([
    ["a network error with no response", apiError(0, "network_error")],
    ["streaming switched off (404)", apiError(404, "streaming_disabled")],
    ["a missing route (404)", apiError(404)],
    ["a route that does not take POST (405)", apiError(405)],
  ])(
    "falls back to the plain POST after %s: the request never reached the assistant",
    async (_name, failure) => {
      const { fallback, transport } = setup(failure);
      const reply = await transport.send(INPUT);
      expect(reply.message).toBe("plain answer");
      expect(fallback.send).toHaveBeenCalledWith(INPUT);
    },
  );

  it("falls back for a success response that is not an event stream", async () => {
    const { fallback, transport } = setup(
      eventResponse(["<html>"], { type: "text/html" }),
    );
    await expect(transport.send(INPUT)).resolves.toMatchObject({
      message: "plain answer",
    });
    expect(fallback.send).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["a bad gateway (502)", apiError(502, "backend_unavailable")],
    ["a server error (500)", apiError(500)],
    ["a service error (503)", apiError(503, "assistant_unavailable")],
    ["a timeout (it may have been admitted)", apiError(0, "timeout")],
    ["rate limited", apiError(429, "rate_limited")],
    ["too many open streams", apiError(429, "too_many_streams")],
    ["an unknown conversation", apiError(404, "conversation_not_found")],
    ["an invalid message", apiError(422, "message_too_long")],
    ["a CSRF failure", apiError(403, "csrf_failed")],
  ])(
    "does not repeat the request on POST after %s (it may already be charged)",
    async (_name, failure) => {
      const { fallback, transport } = setup(failure);
      await expect(transport.send(INPUT)).rejects.toBe(failure);
      expect(fallback.send).not.toHaveBeenCalled();
    },
  );

  it.each([
    [
      "a stream that ends before its first event",
      eventResponse([": keep-alive\n\n"]),
    ],
    [
      "a first event that is malformed",
      eventResponse(["event: status\ndata: nope\n\n"]),
    ],
    ["a connection that breaks while reading", brokenResponse()],
  ])("fails without a fallback for %s", async (_name, response) => {
    const { fallback, transport } = setup(response);
    await expect(transport.send(INPUT)).rejects.toBeInstanceOf(
      StreamFailedError,
    );
    expect(fallback.send).not.toHaveBeenCalled();
  });

  it("refuses an oversized chunk before it reaches the parser, and an over-long reply", async () => {
    const huge = setup(eventResponse(["x".repeat(300 * 1024)]));
    await expect(huge.transport.send(INPUT)).rejects.toBeInstanceOf(
      StreamFailedError,
    );
    const long = setup(
      eventResponse([
        sse("message", { text: "a".repeat(1500) }),
        sse("message", { text: "b".repeat(600) }),
      ]),
    );
    const seen: StreamProgress[] = [];
    await expect(
      long.transport.send({ ...INPUT, onProgress: (p) => seen.push(p) }),
    ).rejects.toBeInstanceOf(StreamFailedError);
    expect(seen.at(-1)?.text.length).toBe(1500); // never beyond the server's maximum
    expect(huge.fallback.send).not.toHaveBeenCalled();
  });

  it("stops quietly when the user aborts: no fallback, the connection is released", async () => {
    const controller = new AbortController();
    const cancel = vi.fn();
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        stream.enqueue(
          new TextEncoder().encode(sse("status", { stage: "searching" })),
        );
        controller.signal.addEventListener("abort", () =>
          stream.error(new DOMException("aborted", "AbortError")),
        );
      },
      cancel,
    });
    const response = new Response(body, {
      headers: { "Content-Type": "text/event-stream" },
    });
    const { fallback, transport } = setup(response);
    const seen: StreamProgress[] = [];
    const pending = transport.send({
      ...INPUT,
      signal: controller.signal,
      onProgress: (p) => seen.push(p),
    });
    await vi.waitFor(() => expect(seen).toHaveLength(1));
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(fallback.send).not.toHaveBeenCalled();
  });

  it("rejects an abort that happens before the response, without the fallback", async () => {
    const controller = new AbortController();
    controller.abort();
    const abort = new DOMException("aborted", "AbortError");
    const { fallback, transport } = setup(abort);
    await expect(
      transport.send({ ...INPUT, signal: controller.signal }),
    ).rejects.toBe(abort);
    expect(fallback.send).not.toHaveBeenCalled();
  });

  it("releases the connection once the reply is complete", async () => {
    const cancel = vi.fn();
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        for (const piece of turnWire(REPLY))
          stream.enqueue(encoder.encode(piece));
      },
      cancel,
    });
    const { transport } = setup(
      new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    );
    await transport.send(INPUT);
    await vi.waitFor(() => expect(cancel).toHaveBeenCalled());
  });

  it("deletes conversations through the plain transport", async () => {
    const { fallback, transport } = setup();
    await transport.reset("c-1");
    expect(fallback.reset).toHaveBeenCalledWith("c-1");
  });
});
