"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { INITIAL_CHAT_STATE, type ChatState } from "./chat-state";
import { classifyFailure } from "./failure";
import { MAX_MESSAGE_LENGTH } from "./limits";
import type { AssistantReply } from "./models";
import { createStreamTransport } from "./stream-transport";
import { createJsonTransport, type AssistantTransport } from "./transport";

const EXPIRED_NOTICE =
  "Your earlier conversation expired, so this is a new one. Earlier answers are no longer remembered.";

const STOPPED_NOTICE =
  "You stopped this answer. Send your question again when you are ready.";

type Options = {
  transport?: AssistantTransport;
  /** The public `ai_assistant_streaming` flag: answers arrive as a validated stream. */
  streaming?: boolean;
};

/**
 * Conversation state and actions. The opaque conversation id lives in memory
 * only: it is not persisted, and no message text is stored in the browser.
 */
export function useAssistantChat({
  transport,
  streaming = false,
}: Options = {}) {
  const [state, setState] = useState<ChatState>(INITIAL_CHAT_STATE);
  const api = useMemo(
    () =>
      transport ??
      (streaming ? createStreamTransport() : createJsonTransport()),
    [transport, streaming],
  );
  const conversationId = useRef<string | null>(null);
  const nextId = useRef(1);
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => () => inFlight.current?.abort(), []);

  const id = () => nextId.current++;

  const request = useCallback(
    async (text: string, controller: AbortController) => {
      const ask = (conversationId: string | null) =>
        api.send({
          conversationId,
          message: text,
          signal: controller.signal,
          onProgress: (progress) => {
            if (!controller.signal.aborted)
              setState((s) => ({ ...s, progress }));
          },
        });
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
        if (controller.signal.aborted) return; // stopped while the reply was arriving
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
          progress: null,
          error: null,
        }));
      } catch (error) {
        if (controller.signal.aborted) return;
        setState((s) => ({
          ...s,
          loading: false,
          progress: null,
          error: { ...classifyFailure(error), text },
        }));
      } finally {
        if (inFlight.current === controller) inFlight.current = null;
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
        progress: null,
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

  /** Abandons the answer being produced; the server cancels the turn. */
  const stop = useCallback(() => {
    if (inFlight.current === null) return;
    inFlight.current.abort();
    inFlight.current = null;
    setState((s) => ({
      ...s,
      entries: [
        ...s.entries,
        { id: id(), kind: "notice", text: STOPPED_NOTICE },
      ],
      loading: false,
      progress: null,
      error: null,
    }));
  }, []);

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
            progress: null,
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

  return { ...state, send, retry, reset, stop };
}
