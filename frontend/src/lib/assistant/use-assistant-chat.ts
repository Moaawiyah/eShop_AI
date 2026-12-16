"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { INITIAL_CHAT_STATE, type ChatState } from "./chat-state";
import { classifyFailure } from "./failure";
import { MAX_MESSAGE_LENGTH } from "./limits";
import type { AssistantReply } from "./models";
import { createJsonTransport, type AssistantTransport } from "./transport";

const EXPIRED_NOTICE =
  "Your earlier conversation expired, so this is a new one. Earlier answers are no longer remembered.";

type Options = { transport?: AssistantTransport };

/**
 * Conversation state and actions. The opaque conversation id lives in memory
 * only: it is not persisted, and no message text is stored in the browser.
 */
export function useAssistantChat({ transport }: Options = {}) {
  const [state, setState] = useState<ChatState>(INITIAL_CHAT_STATE);
  const api = useMemo(() => transport ?? createJsonTransport(), [transport]);
  const conversationId = useRef<string | null>(null);
  const nextId = useRef(1);
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => () => inFlight.current?.abort(), []);

  const id = () => nextId.current++;

  const request = useCallback(
    async (text: string, controller: AbortController) => {
      const ask = (conversationId: string | null) =>
        api.send({ conversationId, message: text, signal: controller.signal });
      try {
        let reply: AssistantReply;
        let expired = false;
        try {
          reply = await ask(conversationId.current);
        } catch (error) {
          // 404: unknown or expired conversation. Start a new one and say so.
          if (classifyFailure(error).kind !== "expired") throw error;
          conversationId.current = null;
          expired = true;
          reply = await ask(null);
        }
        conversationId.current = reply.conversation_id;
        setState((s) => ({
          entries: [
            ...s.entries,
            ...(expired
              ? [{ id: id(), kind: "notice" as const, text: EXPIRED_NOTICE }]
              : []),
            { id: id(), kind: "assistant", reply, query: text },
          ],
          loading: false,
          error: null,
        }));
      } catch (error) {
        if (controller.signal.aborted) return;
        setState((s) => ({
          ...s,
          loading: false,
          error: { ...classifyFailure(error), text },
        }));
      }
    },
    [api],
  );

  const start = useCallback(
    (text: string, appendUser: boolean) => {
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      setState((s) => ({
        entries: appendUser
          ? [...s.entries, { id: id(), kind: "user", text }]
          : s.entries,
        loading: true,
        error: null,
      }));
      void request(text, controller);
    },
    [request],
  );

  const send = useCallback(
    (raw: string): boolean => {
      const text = raw.trim();
      if (text === "" || text.length > MAX_MESSAGE_LENGTH) return false;
      if (state.loading) return false;
      start(text, true);
      return true;
    },
    [start, state.loading],
  );

  const reset = useCallback(async () => {
    inFlight.current?.abort();
    const previous = conversationId.current;
    if (previous) {
      try {
        await api.reset(previous);
      } catch (error) {
        const failure = classifyFailure(error);
        // 404: already gone on the server, which is what was asked for.
        if (failure.kind !== "expired") {
          // 429 and 503 (and others): keep the conversation and offer a retry.
          setState((s) => ({
            ...s,
            loading: false,
            error: { ...failure, text: "", action: "reset" },
          }));
          return;
        }
      }
    }
    conversationId.current = null;
    setState(INITIAL_CHAT_STATE);
  }, [api]);

  const retry = useCallback(() => {
    if (!state.error || state.loading) return;
    if (state.error.action === "reset") void reset();
    else start(state.error.text, false);
  }, [reset, start, state.error, state.loading]);

  return { ...state, send, retry, reset };
}
