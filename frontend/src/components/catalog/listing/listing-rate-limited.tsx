import { formatWait } from "@/lib/auth/form-errors";

import { ListingMessage } from "./listing-message";

/** Shown when this visitor searched too often (429), with the wait the API asked for. */
export function ListingRateLimited({
  retryAfterSeconds,
  retryHref,
}: {
  retryAfterSeconds: number | null;
  retryHref: string;
}) {
  const wait =
    retryAfterSeconds === null
      ? "in a moment"
      : `in ${formatWait(retryAfterSeconds)}`;
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="sr-only">Search</h1>
      <ListingMessage
        tone="error"
        title="Too many searches"
        action={{ href: retryHref, label: "Try again" }}
      >
        <p>You have searched a lot in a short time. Please try again {wait}.</p>
      </ListingMessage>
    </div>
  );
}
