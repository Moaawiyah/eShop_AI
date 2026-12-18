"use client";

import { pluralize } from "@/lib/format/plural";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import type { ChatError } from "@/lib/assistant/chat-state";
import { failureMessage } from "@/lib/assistant/failure";

const FALLBACK_WAIT_SECONDS = 30;

/** Seconds left until `total`; ticks once a second and stops at zero. */
function useCountdown(total: number): number {
  const [left, setLeft] = useState(total);
  useEffect(() => {
    if (left <= 0) return;
    const timer = setTimeout(() => setLeft((value) => value - 1), 1_000);
    return () => clearTimeout(timer);
  }, [left]);
  return left;
}

function RateLimited({
  seconds,
  onRetry,
}: {
  seconds: number;
  onRetry: () => void;
}) {
  const left = useCountdown(seconds);
  return (
    <>
      <p>
        {failureMessage({ kind: "rate_limited", retryAfterSeconds: seconds })}{" "}
        {left > 0
          ? `Please wait ${left} ${pluralize(left, "second")} before trying again.`
          : "You can try again now."}
      </p>
      <Button
        type="button"
        variant="outline"
        disabled={left > 0}
        onClick={onRetry}
        className="self-start"
      >
        Try again
      </Button>
    </>
  );
}

/** Error with a retry; a 429 shows the `Retry-After` wait and enables retry after it. */
export function ChatErrorMessage({
  error,
  onRetry,
}: {
  error: ChatError;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-3 rounded-xl border border-destructive/40 bg-card p-4 text-sm"
    >
      {error.kind === "rate_limited" ? (
        <RateLimited
          seconds={error.retryAfterSeconds ?? FALLBACK_WAIT_SECONDS}
          onRetry={onRetry}
        />
      ) : (
        <>
          <p>
            {error.action === "reset"
              ? "The conversation could not be reset right now. Please try again."
              : failureMessage(error)}
          </p>
          <Button
            type="button"
            variant="outline"
            onClick={onRetry}
            className="self-start"
          >
            Try again
          </Button>
        </>
      )}
    </div>
  );
}
