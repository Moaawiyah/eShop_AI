import { SquareIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { StreamProgress, StreamStage } from "@/lib/assistant/models";

import { AssistantMessage } from "./assistant-message";
import { TypingIndicator } from "./typing-indicator";

/** Fixed progress texts: the server sends only the stage name. */
const STAGE_TEXT: Record<StreamStage, string> = {
  understanding: "Understanding your request…",
  searching: "Searching the catalog…",
  comparing: "Comparing products…",
  writing: "Writing the answer…",
};

type PendingReplyProps = {
  progress: StreamProgress | null;
  onStop: () => void;
};

/**
 * The turn in progress. The status line is the only polite live region and
 * changes at most once per stage, so screen readers hear a few short updates,
 * not every chunk. The partial answer sits in a region that is not announced;
 * the finished reply is announced once when it joins the conversation.
 */
export function PendingReply({ progress, onStop }: PendingReplyProps) {
  const stage = progress?.stage ?? null;
  const partial =
    progress !== null &&
    (progress.text !== "" ||
      progress.products.length > 0 ||
      progress.comparison !== null);
  return (
    <div aria-busy="true" className="flex flex-col items-start gap-3">
      <div className="flex flex-wrap items-center gap-3">
        {stage === null ? (
          <TypingIndicator />
        ) : (
          <p
            role="status"
            className="flex w-fit items-center gap-2 rounded-2xl bg-muted px-4 py-3 text-sm text-muted-foreground"
          >
            <span className="flex gap-1" aria-hidden="true">
              {[0, 1, 2].map((dot) => (
                <span
                  key={dot}
                  className="size-1.5 rounded-full bg-current motion-safe:animate-pulse"
                  style={{ animationDelay: `${dot * 200}ms` }}
                />
              ))}
            </span>
            {STAGE_TEXT[stage]}
          </p>
        )}
        <Button type="button" variant="outline" size="lg" onClick={onStop}>
          <SquareIcon aria-hidden="true" />
          Stop
          <span className="sr-only"> generating the answer</span>
        </Button>
      </div>
      {partial ? (
        <ul aria-live="off" aria-label="Answer in progress" className="w-full">
          <AssistantMessage
            partial
            query=""
            reply={{
              conversation_id: "",
              mode: "assistant",
              intent: null,
              message: progress.text,
              products: progress.products,
              comparison: progress.comparison,
              notice: null,
              fallback_reason: null,
              budget_cents: null,
              min_budget_cents: null,
              suggestions: [],
            }}
          />
        </ul>
      ) : null}
    </div>
  );
}
