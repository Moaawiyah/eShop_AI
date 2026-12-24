/** Request body limits of the `/api/v1/*` proxy (secapp-03), matching the backend's. */

/** `MAX_BODY_BYTES` in `backend/app/api/body_limit.py`. */
export const MAX_BODY_BYTES = 1024 * 1024;
/** The import upload route: the ceiling of the backend's `IMPORT_MAX_UPLOAD_BYTES`. */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const UPLOAD_PATH = "admin/imports/dry-runs";

export function bodyLimit(method: string, path: readonly string[]): number {
  return method === "POST" && path.join("/") === UPLOAD_PATH
    ? MAX_UPLOAD_BYTES
    : MAX_BODY_BYTES;
}

/** True when the declared `Content-Length` alone already exceeds `limit`. */
export function declaresMoreThan(request: Request, limit: number): boolean {
  return Number(request.headers.get("content-length")) > limit;
}

/**
 * The body passed through a byte counter, never collected here: each chunk goes to the backend
 * as it arrives, so a stalled upload holds only what is in flight. The stream fails as soon as
 * it passes `limit`, which aborts the upstream request; `exceeded()` then says why.
 */
export function limitBody(body: ReadableStream<Uint8Array>, limit: number) {
  let size = 0;
  const counter = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      size += chunk.byteLength;
      if (size > limit) controller.error(new Error("request body too large"));
      else controller.enqueue(chunk);
    },
  });
  return {
    stream: body.pipeThrough(counter),
    exceeded: () => size > limit,
  };
}
