"use client";

import { pluralize } from "@/lib/format/plural";
import { SendIcon } from "lucide-react";
import {
  forwardRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { Button } from "@/components/ui/button";
import { MAX_MESSAGE_LENGTH } from "@/lib/assistant/limits";
import { cn } from "@/lib/utils";

const WARN_AT = 1_800;

type ComposerProps = {
  disabled?: boolean;
  /** Returns whether the message was accepted (the draft is cleared then). */
  onSend: (text: string) => boolean;
};

/** Enter sends, Shift+Enter inserts a newline; 2,000 characters at most. */
export const Composer = forwardRef<HTMLTextAreaElement, ComposerProps>(
  function Composer({ disabled, onSend }, ref) {
    const [draft, setDraft] = useState("");
    const length = draft.length;
    const left = MAX_MESSAGE_LENGTH - length;
    const empty = draft.trim() === "";

    function submit(event?: FormEvent) {
      event?.preventDefault();
      if (!empty && !disabled && onSend(draft)) setDraft("");
    }

    function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
      // Enter while composing (IME) confirms the composition; it must not send.
      if (
        event.key !== "Enter" ||
        event.shiftKey ||
        event.nativeEvent.isComposing
      ) {
        return;
      }
      event.preventDefault();
      submit();
    }

    return (
      <form onSubmit={submit} className="flex flex-col gap-2">
        <label htmlFor="assistant-message" className="text-sm font-medium">
          Ask the shopping assistant
        </label>
        <div className="flex items-end gap-2">
          <textarea
            id="assistant-message"
            ref={ref}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            maxLength={MAX_MESSAGE_LENGTH}
            rows={2}
            aria-describedby="assistant-hint assistant-count"
            placeholder="For example: a laptop for video editing under $1,500"
            className="min-h-16 w-full resize-y rounded-lg border border-input bg-transparent px-3 py-2 text-base transition-colors outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm dark:bg-input/30"
          />
          <Button
            type="submit"
            size="icon-lg"
            disabled={empty || disabled}
            aria-label="Send message"
            className="size-11 shrink-0"
          >
            <SendIcon aria-hidden="true" />
          </Button>
        </div>
        <div className="flex flex-wrap justify-between gap-x-4 text-xs text-muted-foreground">
          <p id="assistant-hint">Enter to send, Shift+Enter for a new line.</p>
          <p
            id="assistant-count"
            className={cn(
              "tabular-nums",
              left <= 0 && "font-semibold text-destructive",
            )}
          >
            <span aria-hidden="true">
              {length} / {MAX_MESSAGE_LENGTH}
            </span>
            <span className="sr-only">
              {left} {pluralize(left, "character")} left
            </span>
          </p>
        </div>
        {/* Announced only near the limit, so typing is not interrupted. */}
        <p role="status" className="sr-only">
          {length >= WARN_AT
            ? left <= 0
              ? "Character limit reached."
              : `${left} characters left.`
            : ""}
        </p>
      </form>
    );
  },
);
