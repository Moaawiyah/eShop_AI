import "server-only";

import { ApiError } from "@/lib/api/errors";

/** Outcome of a catalog read that pages handle without throwing. */
export type Loaded<T> =
  { kind: "ok"; data: T } | { kind: "not_found" } | { kind: "invalid" };

/** 429: this visitor searched too often; `null` when the API gave no wait. */
export type RateLimited = {
  kind: "rate_limited";
  retryAfterSeconds: number | null;
};

/**
 * Maps expected API failures (404, 422) to a result; anything else (network,
 * 5xx) is rethrown to the route error boundary, which shows no details.
 */
export async function load<T>(read: () => Promise<T>): Promise<Loaded<T>> {
  try {
    return { kind: "ok", data: await read() };
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 404) return { kind: "not_found" };
      if (error.status === 422) return { kind: "invalid" };
    }
    throw error;
  }
}

/** `load` for listings, whose keyword searches are limited per visitor (429). */
export async function loadListing<T>(
  read: () => Promise<T>,
): Promise<Loaded<T> | RateLimited> {
  try {
    return await load(read);
  } catch (error) {
    if (error instanceof ApiError && error.status === 429) {
      return {
        kind: "rate_limited",
        retryAfterSeconds: error.retryAfterSeconds,
      };
    }
    throw error;
  }
}
