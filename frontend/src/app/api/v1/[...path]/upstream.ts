/** Pure helpers for the `/api/v1/*` proxy route (kept out of `route.ts`). */

export const REQUEST_HEADERS = [
  "accept",
  "content-type",
  "cookie",
  // Forwarded so the backend can verify the browser origin (SHOP-019).
  "origin",
  // Referer is the Origin fallback of the backend's CSRF checks (SHOP-032).
  "referer",
  "x-csrf-token",
  // Checkout idempotency (SHOP-037): one key per order attempt.
  "idempotency-key",
  // Client address for rate limits (SHOP-033). The server preload
  // (server/trusted-proxy.cjs, T-19) has already reduced it to one resolved
  // address; the backend trusts it only from this server's address.
  "x-forwarded-for",
  "x-request-id",
] as const;

export const RESPONSE_HEADERS = [
  "content-type",
  "cache-control",
  "set-cookie",
  "x-request-id",
  "allow",
  "retry-after",
  "location",
  // Tells buffering proxies not to hold a server-sent event stream (SHOP-071).
  "x-accel-buffering",
] as const;

/** The one route whose response is an event stream that outlives a normal call. */
export const STREAM_PATH = "assistant/messages/stream";

export function filterHeaders(
  source: Headers,
  allowed: readonly string[],
): Headers {
  const result = new Headers();
  for (const name of allowed) {
    const value = source.get(name);
    if (value !== null) result.set(name, value);
  }
  return result;
}

/** Rejects empty, `.`, `..` and separator-bearing segments (path traversal). */
export function isSafeSegments(segments: readonly string[]): boolean {
  return (
    segments.length > 0 &&
    segments.every(
      (segment) =>
        segment !== "" &&
        segment !== "." &&
        segment !== ".." &&
        !/[/\\\u0000]/.test(segment),
    )
  );
}

export function buildUpstreamUrl(
  backend: string,
  segments: readonly string[],
  search: string,
): string {
  const path = segments.map(encodeURIComponent).join("/");
  return `${backend}/api/v1/${path}${search}`;
}

function problem(
  status: number,
  title: string,
  code: string,
  detail: string,
): Response {
  return Response.json(
    { type: "about:blank", title, status, code, detail },
    {
      status,
      headers: {
        "Content-Type": "application/problem+json",
        "Cache-Control": "no-store",
      },
    },
  );
}

export function badRequest(): Response {
  return problem(400, "Bad Request", "bad_request", "The request is invalid.");
}

export function tooLarge(): Response {
  return problem(
    413,
    "Content Too Large",
    "request_too_large",
    "The request body is too large.",
  );
}

/**
 * A body in abnormally many tiny chunks. `Connection: close` makes Node drop the connection
 * after the answer, so it stops parsing the rest.
 */
export function tooFragmented(): Response {
  const response = problem(
    400,
    "Bad Request",
    "request_fragmented",
    "The request body was sent in too many small pieces.",
  );
  response.headers.set("Connection", "close");
  return response;
}

export function badGateway(): Response {
  return problem(
    502,
    "Bad Gateway",
    "backend_unavailable",
    "The service is temporarily unavailable.",
  );
}
