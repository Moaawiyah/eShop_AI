import "server-only";

import {
  errorFields,
  formatLine,
  writeLine,
} from "../../../server/log-format.cjs";
import { currentRequestId } from "../../../server/request-id.cjs";

import { isTimeout } from "./client";
import { ApiError } from "./errors";
import { newTrace, traceRead, type ReadTrace } from "./read-trace";

const LOGGER = "frontend.pages";
/** Answers that pages handle: signed out, not allowed, no such item, invalid filter. */
const ORDINARY = new Set([401, 403, 404, 422]);

/** An outage fails every read of every page: at most this many lines per interval. */
export const MAX_LINES = 20;
export const WINDOW_MS = 10_000;
let failures = 0;

function endWindow(): void {
  const count = failures - MAX_LINES;
  failures = 0;
  if (count <= 0) return;
  writeLine(
    formatLine({
      level: "ERROR",
      logger: LOGGER,
      event: "backend read failures not logged",
      extra: { count },
    }),
  );
}

/**
 * Not a failure of the backend: Next.js rejects a `fetch` with its own marked error to postpone
 * it while prerendering, and a caller may cancel its read.
 */
function isIntended(error: unknown): boolean {
  return (
    error instanceof Error && ("digest" in error || error.name === "AbortError")
  );
}

/** The step that failed; none for a complete answer with an error status. */
function failedPhase(status: number, cause: unknown, trace: ReadTrace) {
  if (status === 0) return trace.phase;
  return cause ? "body" : undefined;
}

function logFailure(endpoint: string, error: unknown, trace: ReadTrace): void {
  const { cause, status } =
    error instanceof ApiError ? error : { cause: error, status: 0 };
  if (isIntended(cause) || (!cause && ORDINARY.has(status))) return;
  failures += 1;
  if (failures === 1) setTimeout(endWindow, WINDOW_MS).unref?.();
  if (failures > MAX_LINES) return;
  const { exc_type, code } = errorFields(cause ?? error);
  writeLine(
    formatLine({
      level: "ERROR",
      logger: LOGGER,
      event: "backend read failed",
      correlationId: currentRequestId(),
      extra: {
        method: "GET",
        endpoint,
        status: status || undefined,
        exc_type,
        code,
        phase: failedPhase(status, cause, trace),
        new_connection: trace.newConnection,
        timed_out: isTimeout(cause),
        repeated: trace.repeated,
      },
    }),
  );
}

/**
 * Runs a page read and logs it when it fails: a page may answer 200 without the content it
 * needed (SHOP-086). `endpoint` is the route template, so neither identifiers nor the query are
 * written.
 */
export async function loggingFailure<T>(
  endpoint: string,
  read: () => Promise<T>,
): Promise<T> {
  const trace = newTrace();
  try {
    return await traceRead(trace, read);
  } catch (error) {
    logFailure(endpoint, error, trace);
    throw error;
  }
}
