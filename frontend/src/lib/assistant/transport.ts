import { browserApi } from "@/lib/api/browser-client";
import type { ApiClient } from "@/lib/api/client";

import type {
  AssistantMessageRequest,
  AssistantReply,
  StreamProgress,
} from "./models";

/** LLM replies take longer than catalog reads. */
const SEND_TIMEOUT_MS = 30_000;

export type SendInput = {
  /** Null starts a new conversation. */
  conversationId: string | null;
  message: string;
  signal?: AbortSignal;
  /** Streaming transports report what has been delivered so far. */
  onProgress?: (progress: StreamProgress) => void;
};

/**
 * How the chat talks to the backend. The chat depends on this interface, so the
 * JSON transport and the streaming (SSE) transport are interchangeable.
 */
export type AssistantTransport = {
  send(input: SendInput): Promise<AssistantReply>;
  /** Deletes the server-side conversation (204). */
  reset(conversationId: string): Promise<void>;
};

/** JSON transport over the single typed API client (CSRF and errors handled). */
export function createJsonTransport(
  api: Pick<ApiClient, "request"> = browserApi,
): AssistantTransport {
  return {
    send: ({ conversationId, message, signal }) => {
      const body: AssistantMessageRequest = {
        conversation_id: conversationId,
        message,
      };
      return api.request<AssistantReply>("POST", "/api/v1/assistant/messages", {
        body,
        signal,
        timeoutMs: SEND_TIMEOUT_MS,
      });
    },
    reset: (conversationId) =>
      api.request<void>(
        "DELETE",
        `/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}`,
      ),
  };
}
