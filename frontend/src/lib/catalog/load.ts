import "server-only";

import { ApiError } from "@/lib/api/errors";

/** Outcome of a catalog read that pages handle without throwing. */
export type Loaded<T> =
  { kind: "ok"; data: T } | { kind: "not_found" } | { kind: "invalid" };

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
