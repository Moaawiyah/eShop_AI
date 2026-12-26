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
 * A body is refused as abnormally fragmented when a run of this many chunks carries fewer than
 * 16 bytes each on average. Parsing such chunks occupies Node for every other request. Counted
 * per run, so bytes sent earlier cannot pay for a later flood of tiny chunks.
 */
export const FRAGMENT_RUN_CHUNKS = 1000;
const MIN_RUN_BYTES = FRAGMENT_RUN_CHUNKS * 16;

function fragmentDetector() {
  let chunks = 0;
  let bytes = 0;
  return (size: number): boolean => {
    chunks += 1;
    bytes += size;
    if (chunks < FRAGMENT_RUN_CHUNKS) return false;
    const fragmented = bytes < MIN_RUN_BYTES;
    chunks = 0;
    bytes = 0;
    return fragmented;
  };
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
 * stream fails as soon as it passes `limit` or is abnormally fragmented, which aborts the
 * upstream request; `exceeded()` and `fragmented()` then say why.
 */
export function limitBody(body: ReadableStream<Uint8Array>, limit: number) {
  let total = 0;
  let shredded = false;
  const isShredded = fragmentDetector();
  const merged = merger();
  const counter = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, output) {
      total += chunk.byteLength;
      shredded = isShredded(chunk.byteLength);
      if (total <= limit && !shredded) return merged.add(chunk, output);
      merged.discard();
      output.error(new Error("request body refused"));
    },
    flush: (output) => merged.release(output),
  });
  return {
    stream: body.pipeThrough(counter),
    exceeded: () => total > limit,
    fragmented: () => shredded,
  };
}
