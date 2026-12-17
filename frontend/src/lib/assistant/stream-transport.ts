import { browserApi } from "@/lib/api/browser-client";
import type { ApiClient } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

import {
  EMPTY_PROGRESS,
  type AssistantMessageRequest,
  type AssistantReply,
  type StreamProgress,
} from "./models";
import { createSseParser, StreamProtocolError } from "./sse";
import { parseStreamEvent } from "./stream-events";
import {
  createJsonTransport,
  type AssistantTransport,
  type SendInput,
} from "./transport";

const STREAM_PATH = "/api/v1/assistant/messages/stream";
/** Above the server's default stream lifetime (150 s); the server ends it first. */
const STREAM_TIMEOUT_MS = 180_000;

/** The stream failed after it had started: the answer cannot be trusted or completed. */
export class StreamFailedError extends Error {
  constructor() {
    super("The answer stream failed");
    this.name = "StreamFailedError";
  }
}

/**
 * Failures that mean "streaming is not available here" rather than "this
 * request is wrong": a network error, a server or proxy error, or a missing
 * route. Everything else (429, 422, 403, an unknown conversation) is the
 * answer, and the plain POST would only repeat it.
 */
function streamingUnavailable(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  if (error.status === 0 || error.status >= 500) return true;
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
    throw new StreamProtocolError("not an event stream");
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
 * reply the POST route returns. If the stream cannot be started (or dies
 * before its first event) the plain POST answers instead; a stream that fails
 * later is an error, never a half answer.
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
        const unavailable =
          error instanceof StreamProtocolError ||
          error instanceof TypeError ||
          streamingUnavailable(error);
        if (received.events === 0 && unavailable) return fallback.send(input);
        if (error instanceof ApiError || error instanceof StreamFailedError) {
          throw error;
        }
        throw new StreamFailedError();
      }
    },
  };
}
