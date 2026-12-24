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

/**
 * The whole request body, or `"too-large"` as soon as it is known to exceed `limit`: from
 * `Content-Length` before reading, and by counting the stream when there is none.
 */
export async function readBody(
  request: Request,
  limit: number,
): Promise<Uint8Array<ArrayBuffer> | null | "too-large"> {
  if (Number(request.headers.get("content-length")) > limit) {
    return "too-large";
  }
  if (request.body === null) return null;
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      return "too-large";
    }
    chunks.push(value);
  }
  const body = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body;
}
