import { ApiError } from "@/lib/api/errors";

import { adminErrorMessage } from "./messages";

export type Loaded<T> =
  | { ok: true; data: T }
  | { ok: false; message: string; correlationId: string | null };

/** Runs a server read and turns a failure into a displayable, safe result. */
export async function loadResult<T>(
  read: () => Promise<T>,
): Promise<Loaded<T>> {
  try {
    return { ok: true, data: await read() };
  } catch (error) {
    return {
      ok: false,
      message: adminErrorMessage(error),
      correlationId: error instanceof ApiError ? error.correlationId : null,
    };
  }
}

/** Positive integer page from a URL parameter; anything else is page 1. */
export function pageParam(raw: string | string[] | undefined): number {
  const value = Number(typeof raw === "string" ? raw : raw?.[0]);
  return Number.isSafeInteger(value) && value >= 1 ? value : 1;
}
