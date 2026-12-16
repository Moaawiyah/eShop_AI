import { ApiError } from "@/lib/api/errors";

export type AssistantFailure =
  | { kind: "rate_limited"; retryAfterSeconds: number | null }
  /** 404: the conversation is unknown or expired. */
  | { kind: "expired" }
  | { kind: "invalid" }
  | { kind: "failed" };

/** Maps a client error to the states the chat designs for (no raw details). */
export function classifyFailure(error: unknown): AssistantFailure {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      return {
        kind: "rate_limited",
        retryAfterSeconds: error.retryAfterSeconds,
      };
    }
    if (error.status === 404) return { kind: "expired" };
    if (error.status === 422) return { kind: "invalid" };
  }
  return { kind: "failed" };
}

/** User-facing text for a failure; never includes backend details. */
export function failureMessage(failure: AssistantFailure): string {
  switch (failure.kind) {
    case "rate_limited":
      return "You have sent a lot of messages in a short time.";
    case "invalid":
      return "That message could not be sent. Check its length and try again.";
    case "expired":
    case "failed":
      return "The assistant could not answer right now. Please try again.";
  }
}
