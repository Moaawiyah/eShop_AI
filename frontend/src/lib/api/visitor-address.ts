import "server-only";

import { isIP } from "node:net";

type HeaderSource = { get(name: string): string | null };

/**
 * The visitor's address for a backend call made while rendering on this server.
 *
 * `server/trusted-proxy.cjs` has already replaced whatever the client sent with exactly one
 * resolved address (T-19), so a single valid IP is the only value that can be legitimate here.
 * Anything else (several entries, text, no header) is not forwarded: the backend then counts the
 * request against this server's own address, which is stricter, never looser.
 */
export function visitorAddress(source: HeaderSource): string | null {
  const value = source.get("x-forwarded-for")?.trim() ?? "";
  return isIP(value) === 0 ? null : value;
}
