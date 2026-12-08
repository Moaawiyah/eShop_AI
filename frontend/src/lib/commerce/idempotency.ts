import { ApiError } from "@/lib/api/errors";

/** Allowed by the API: 16 to 64 characters of `[A-Za-z0-9_-]`. */
export function newIdempotencyKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  // Insecure contexts (plain HTTP on a LAN host) have no randomUUID.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * Whether the same order attempt may still have been processed, so a retry
 * must reuse its key (network failure, timeout, 429 or a server error). Every
 * other answer is definitive: the next attempt gets a new key.
 */
export function isIndeterminate(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.status === 0 || error.status === 429 || error.status >= 500)
  );
}
