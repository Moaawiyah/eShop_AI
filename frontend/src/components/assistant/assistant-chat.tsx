"use client";

import { MessageSquarePlusIcon } from "lucide-react";
import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { STARTER_PROMPTS } from "@/lib/assistant/limits";
import { useAssistantChat } from "@/lib/assistant/use-assistant-chat";
import type { AssistantTransport } from "@/lib/assistant/transport";

import {
  AssistantMessage,
  NoticeMessage,
  UserMessage,
} from "./assistant-message";
import { ChatErrorMessage } from "./chat-error";
import { Composer } from "./composer";
import { Suggestions } from "./suggestions";
import { PendingReply } from "./pending-reply";

// Only the mock provider is approved (the real one is disabled by default). Enabling a real
// provider (SHOP-074) must make this depend on the configured provider.
const DEMO_LABEL =
  "Demo assistant: replies come from a built-in mock, not a live AI model.";

type AssistantChatProps = {
  /** Public flag; `false` adds a note that answers fall back to search. */
  assistantEnabled?: boolean;
  /** Replaceable transport (tests). */
  transport?: AssistantTransport;
  /** Public `ai_assistant_streaming` flag: answers stream (validated content only). */
  streaming?: boolean;
};

export function AssistantChat({
  assistantEnabled = true,
  transport,
  streaming = false,
}: AssistantChatProps) {
  const chat = useAssistantChat({ transport, streaming });
  const composer = useRef<HTMLTextAreaElement>(null);
  const lastEntry = useRef<HTMLLIElement>(null);
  const count = chat.entries.length;
  const lastId = chat.entries.at(-1)?.id;

  // Bring a new turn into view; keep focus where the user is typing.
  useEffect(() => {
    if (count > 0) lastEntry.current?.scrollIntoView?.({ block: "start" });
  }, [lastId, count]);

  function send(text: string): boolean {
    const accepted = chat.send(text);
    composer.current?.focus();
    return accepted;
  }

  function stop() {
    chat.stop();
    composer.current?.focus();
  }

  async function reset() {
    await chat.reset();
    composer.current?.focus();
  }

  const newest = chat.entries.at(-1);
  return (
    <section aria-labelledby="assistant-title" className="flex flex-col gap-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="assistant-title" className="text-title font-semibold">
            Shopping assistant
          </h1>
          <p className="mt-1 max-w-prose text-muted-foreground">
            Describe what you need. Prices and availability always come from the
            live catalog, and the assistant never places orders.
          </p>
          {assistantEnabled ? (
            <p className="mt-1 text-sm text-muted-foreground">{DEMO_LABEL}</p>
          ) : null}
        </div>
        <Button
          type="button"
          variant="outline"
          size="lg"
          disabled={count === 0 && !chat.loading}
          onClick={reset}
        >
          <MessageSquarePlusIcon aria-hidden="true" />
          New conversation
        </Button>
      </header>
      {!assistantEnabled ? (
        <p role="status" className="rounded-xl border bg-muted p-4 text-sm">
          The AI assistant is switched off. Messages are answered with a keyword
          search of the catalog instead.
        </p>
      ) : null}
      <div
        role="log"
        aria-live="polite"
        aria-relevant="additions"
        aria-label="Conversation"
        className="flex flex-col gap-6"
      >
        {count === 0 ? (
          <div className="flex flex-col gap-3 rounded-2xl border border-dashed p-6">
            <h2 className="font-medium">Try asking</h2>
            <Suggestions
              label="Suggested questions"
              items={STARTER_PROMPTS}
              disabled={chat.loading}
              onPick={send}
            />
          </div>
        ) : (
          <ol className="flex flex-col gap-6">
            {chat.entries.map((entry) => {
              const ref = entry === newest ? lastEntry : undefined;
              if (entry.kind === "user") {
                return <UserMessage key={entry.id} text={entry.text} />;
              }
              if (entry.kind === "notice") {
                return <NoticeMessage key={entry.id} text={entry.text} />;
              }
              return (
                <AssistantMessage
                  key={entry.id}
                  reply={entry.reply}
                  query={entry.query}
                  itemRef={ref}
                >
                  {entry === newest && !chat.loading ? (
                    <Suggestions
                      label="Suggested follow-ups"
                      items={entry.reply.suggestions}
                      onPick={send}
                    />
                  ) : null}
                </AssistantMessage>
              );
            })}
          </ol>
        )}
        {chat.loading ? (
          <PendingReply progress={chat.progress} onStop={stop} />
        ) : null}
      </div>
      {chat.error ? (
        <ChatErrorMessage error={chat.error} onRetry={chat.retry} />
      ) : null}
      <Composer ref={composer} disabled={chat.loading} onSend={send} />
    </section>
  );
}
