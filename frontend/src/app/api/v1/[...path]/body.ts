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

/** Small chunks are collected up to this size before they are written upstream. */
const MERGE_BYTES = 64 * 1024;
/** The longest a collected byte waits for more: a stalled body still moves on. */
const MERGE_WAIT_MS = 50;

/**
 * Merges small chunks. `fetch` writes every chunk it is given as a framed socket write of its
 * own, so a body sent in one-byte chunks cost about 500 bytes of memory per byte.
 */
function merger() {
  let held: Uint8Array | null = null;
  let size = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  type Output = TransformStreamDefaultController<Uint8Array>;
  const discard = () => {
    clearTimeout(timer);
    timer = undefined;
    size = 0;
  };
  const release = (output: Output) => {
    const ready = size > 0 ? held?.slice(0, size) : undefined;
    discard();
    if (ready) output.enqueue(ready);
  };
  return {
    discard,
    release,
    add(chunk: Uint8Array, output: Output) {
      if (size + chunk.byteLength > MERGE_BYTES) release(output);
      if (chunk.byteLength >= MERGE_BYTES) return output.enqueue(chunk);
      held ??= new Uint8Array(MERGE_BYTES);
      held.set(chunk, size);
      size += chunk.byteLength;
      timer ??= setTimeout(() => {
        try {
          release(output);
        } catch {
          // The stream failed or was cancelled meanwhile: there is nowhere to send to.
          discard();
        }
      }, MERGE_WAIT_MS);
    },
  };
}

/**
 * The body passed through a byte counter, never collected here: chunks go to the backend as
 * they arrive (small ones merged), so a stalled upload holds only what is in flight. The
 * stream fails as soon as it passes `limit`, which aborts the upstream request; `exceeded()`
 * then says why.
 */
export function limitBody(body: ReadableStream<Uint8Array>, limit: number) {
  let total = 0;
  const merged = merger();
  const counter = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, output) {
      total += chunk.byteLength;
      if (total <= limit) return merged.add(chunk, output);
      merged.discard();
      output.error(new Error("request body too large"));
    },
    flush: (output) => merged.release(output),
  });
  return {
    stream: body.pipeThrough(counter),
    exceeded: () => total > limit,
  };
}
