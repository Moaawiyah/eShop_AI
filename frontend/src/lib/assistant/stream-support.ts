/** Test helpers for streamed assistant replies (not imported by application code). */
import { vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import type { AssistantReply } from "./models";

export const sse = (event: string, data: unknown): string =>
  `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

/** A complete, valid turn as the server sends it. */
export function turnWire(reply: AssistantReply): string[] {
  return [
    sse("status", { stage: "understanding" }),
    sse("status", { stage: "searching" }),
    sse("status", { stage: "writing" }),
    sse("products", { products: reply.products }),
    ...reply.message.split(/(?<= )/).map((text) => sse("message", { text })),
    sse("done", reply),
  ];
}

/** A response whose body delivers `chunks` (strings) and then ends or stays open. */
export function eventResponse(
  chunks: string[],
  { end = true, type = "text/event-stream; charset=utf-8" } = {},
): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      if (end) controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": type },
  });
}

/** `api.open` that answers with the given responses or errors, one per call. */
export function fakeApi(...results: (Response | Error | DOMException)[]) {
  const open = vi.fn();
  for (const result of results) {
    if (result instanceof Response) open.mockResolvedValueOnce(result);
    else open.mockRejectedValueOnce(result);
  }
  return { open };
}

export function apiError(status: number, code = "http_error"): ApiError {
  return new ApiError({ status, code, title: "Failed", detail: "Failed" });
}

/** A body that fails while it is being read (a dropped connection). */
export function brokenResponse(): Response {
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      controller.error(new TypeError("network error"));
    },
  });
  return new Response(body, {
    headers: { "Content-Type": "text/event-stream" },
  });
}
