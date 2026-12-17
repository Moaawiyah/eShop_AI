import { browserApi } from "@/lib/api/browser-client";
import type { ApiClient } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

import {
  EMPTY_PROGRESS,
  type AssistantMessageRequest,
  type AssistantReply,
  type StreamProgress,
} from "./models";
import { MAX_REPLY_CHARS } from "./limits";
import { createSseParser, MAX_EVENT_CHARS, StreamProtocolError } from "./sse";
import { parseStreamEvent } from "./stream-events";
import {
  createJsonTransport,
  type AssistantTransport,
  type SendInput,
} from "./transport";

const STREAM_PATH = "/api/v1/assistant/messages/stream";
/** Above the server's largest allowed stream lifetime (170 s); the server ends it first. */
const STREAM_TIMEOUT_MS = 180_000;

/** The stream failed after it had started: the answer cannot be trusted or completed. */
export class StreamFailedError extends Error {
  constructor() {
    super("The answer stream failed");
    this.name = "StreamFailedError";
  }
}

/** A 2xx response that is not an event stream (an HTML error page from a proxy). */
class NotAnEventStreamError extends StreamProtocolError {
  constructor() {
    super("not an event stream");
  }
}

/**
 * The only failures after which the plain POST may be tried: the request provably
 * never reached the assistant, so it was not admitted and nothing was charged. That is
 * a network error with no response at all, a missing or switched-off route (404
 * `streaming_disabled` or a plain 404, 405) and, below, a 2xx that is not an event
 * stream. A 5xx or a timeout is NOT here: the backend may already have admitted the
 * request, and the POST would be charged to the same limits a second time. 429, 422,
 * 403 and an unknown conversation are the answer itself.
 */
function neverAdmitted(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  if (error.status === 0) return error.code === "network_error";
  if (error.status === 405) return true;
  return error.status === 404 && error.code !== "conversation_not_found";
}

async function readStream(
  response: Response,
  input: SendInput,
  received: { events: number },
): Promise<AssistantReply> {
  if (
    !response.headers.get("content-type")?.includes("text/event-stream") ||
    response.body === null
  ) {
    throw new NotAnEventStreamError();
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createSseParser();
  let progress: StreamProgress = EMPTY_PROGRESS;
  const report = (next: StreamProgress) => {
    progress = next;
    input.onProgress?.(progress);
  };
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) throw new StreamProtocolError("ended early");
      // Checked before the bytes reach the parser buffer.
      if (value.byteLength > MAX_EVENT_CHARS) {
        throw new StreamProtocolError("chunk too large");
      }
      for (const message of parser.feed(
        decoder.decode(value, { stream: true }),
      )) {
        const event = parseStreamEvent(message);
        if (event === null) continue;
        received.events += 1;
        switch (event.event) {
          case "status":
            report({ ...progress, stage: event.data.stage });
            break;
          case "products":
            report({ ...progress, products: event.data.products });
            break;
          case "comparison":
            report({ ...progress, comparison: event.data.comparison });
            break;
          case "message":
            if (
              progress.text.length + event.data.text.length >
              MAX_REPLY_CHARS
            ) {
              throw new StreamProtocolError("reply too long"); // the server never sends this
            }
            report({ ...progress, text: progress.text + event.data.text });
            break;
          case "error":
            throw new StreamFailedError();
          case "done":
            return event.data;
        }
      }
    }
  } finally {
    void reader.cancel().catch(() => undefined);
  }
}

type Options = {
  api?: Pick<ApiClient, "open">;
  /** Used when the stream cannot be started, and for resets. */
  fallback?: AssistantTransport;
};

/**
 * Server-sent events over `fetch` (EventSource cannot send the CSRF header).
 * Shows what the server has validated as it arrives and ends with the same
 * reply the POST route returns. If the request provably never reached the
 * assistant (see `neverAdmitted`) the plain POST answers instead; any other
 * failure is an error with a retry, never a half answer and never a second charge.
 */
export function createStreamTransport({
  api = browserApi,
  fallback = createJsonTransport(),
}: Options = {}): AssistantTransport {
  return {
    reset: (conversationId) => fallback.reset(conversationId),
    async send(input) {
      const received = { events: 0 };
      try {
        const body: AssistantMessageRequest = {
          conversation_id: input.conversationId,
          message: input.message,
        };
        const response = await api.open("POST", STREAM_PATH, {
          body,
          signal: input.signal,
          timeoutMs: STREAM_TIMEOUT_MS,
          headers: { Accept: "text/event-stream" },
        });
        return await readStream(response, input, received);
      } catch (error) {
        if (input.signal?.aborted) throw error; // the user stopped it
        const safeToRepeat =
          error instanceof NotAnEventStreamError || neverAdmitted(error);
        if (received.events === 0 && safeToRepeat) return fallback.send(input);
        if (error instanceof ApiError || error instanceof StreamFailedError) {
          throw error;
        }
        throw new StreamFailedError();
      }
    },
  };
}
