import "server-only";

import {
  errorFields,
  formatLine,
  writeLine,
} from "../../../server/log-format.cjs";

import { markRepeated } from "./read-trace";

/** A connection that ended before the answer began: `fetch` rejects only until the headers. */
const CLOSED_CODES = new Set(["UND_ERR_SOCKET", "ECONNRESET", "EPIPE"]);
/** `fetch` reports the socket error as the cause of its own `TypeError`; bounded for cycles. */
const MAX_CAUSES = 5;

function connectionClosed(error: unknown): boolean {
  let current = error;
  for (let depth = 0; depth < MAX_CAUSES; depth += 1) {
    if (!(current instanceof Error)) return false;
    if ("code" in current && CLOSED_CODES.has(String(current.code))) {
      return true;
    }
    current = current.cause;
  }
  return false;
}

type Context = {
  logger: string;
  requestId?: string | null;
  /** Aborted when the visitor has gone away: nothing is repeated for nobody. */
  client?: AbortSignal;
};

/**
 * `fetch` that repeats a GET or HEAD exactly once when the backend closed the connection before
 * answering (SHOP-086): a backend that shuts down may close a kept-alive connection just as it
 * is reused. Any other method is sent once, because the backend may already have acted on it.
 * Both attempts share `init.signal`, so the caller's time limit covers them together.
 */
export async function fetchRepeatingReads(
  input: string | URL,
  init: RequestInit | undefined,
  { logger, requestId, client }: Context,
): Promise<Response> {
  const method = init?.method ?? "GET";
  try {
    return await fetch(input, init);
  } catch (error) {
    const read = method === "GET" || method === "HEAD";
    const over = init?.signal?.aborted || client?.aborted;
    if (!read || over || !connectionClosed(error)) throw error;
    const { exc_type, code } = errorFields(error);
    writeLine(
      formatLine({
        level: "INFO",
        logger,
        event: "backend read repeated",
        correlationId: requestId,
        extra: { method, exc_type, code },
      }),
    );
  }
  markRepeated();
  return fetch(input, init);
}
