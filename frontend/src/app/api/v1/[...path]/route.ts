import { fetchRepeatingReads } from "@/lib/api/repeat-read";
import { getServerConfig } from "@/lib/config/server";

import {
  errorFields,
  formatLine,
  writeLine,
} from "../../../../../server/log-format.cjs";
import {
  REQUEST_ID_HEADER,
  resolveRequestId,
} from "../../../../../server/request-id.cjs";

import { bodyLimit, declaresMoreThan, limitBody } from "./body";
import {
  badGateway,
  badRequest,
  buildUpstreamUrl,
  filterHeaders,
  isSafeSegments,
  REQUEST_HEADERS,
  RESPONSE_HEADERS,
  STREAM_PATH,
  tooFragmented,
  tooLarge,
} from "./upstream";

/**
 * Same-origin proxy for `/api/v1/*` (ARCHITECTURE 6.5). A route handler, not
 * `rewrites`: the backend URL is read from the environment at request time,
 * which `rewrites` (fixed at build time in standalone output) cannot do.
 * Only `/api/v1/*` is proxied; `/health/*` is never exposed.
 */
const UPSTREAM_TIMEOUT_MS = 10_000;
/** The assistant stream may run up to the backend's lifetime cap (`AI_STREAM_MAX_SECONDS`, at most 170 s). */
const STREAM_UPSTREAM_TIMEOUT_MS = 180_000;

type Context = { params: Promise<{ path: string[] }> };

/**
 * A normal call is cut off after 10 s. The event stream gets its own longer
 * limit and also ends when the browser goes away, which cancels the turn
 * behind it (the backend stops work for a disconnected client).
 */
function upstreamSignal(request: Request, path: string[]): AbortSignal {
  if (path.join("/") !== STREAM_PATH) {
    return AbortSignal.timeout(UPSTREAM_TIMEOUT_MS);
  }
  return AbortSignal.any([
    request.signal,
    AbortSignal.timeout(STREAM_UPSTREAM_TIMEOUT_MS),
  ]);
}

async function forward(
  request: Request,
  path: string[],
  requestId: string,
): Promise<Response> {
  if (!isSafeSegments(path)) return badRequest();

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  const limit = bodyLimit(request.method, path);
  if (hasBody && declaresMoreThan(request, limit)) return tooLarge();
  const body =
    hasBody && request.body ? limitBody(request.body, limit) : undefined;
  try {
    const url = buildUpstreamUrl(
      getServerConfig().backendInternalUrl,
      path,
      new URL(request.url).search,
    );
    const outgoing = filterHeaders(request.headers, REQUEST_HEADERS);
    // One ID follows the request into the backend's logs; a malformed one is replaced.
    outgoing.set(REQUEST_ID_HEADER, requestId);
    const upstream = await fetchRepeatingReads(
      url,
      {
        method: request.method,
        headers: outgoing,
        body: body?.stream,
        // Required by Node when streaming a request body.
        ...(body ? { duplex: "half" } : {}),
        // Without this, some Node versions (seen on 26.0.0) turn a 401 answer to a streamed body
        // into a network error: `fetch` wants to resend it. The `Cookie` header is sent either way.
        credentials: "omit",
        redirect: "manual",
        cache: "no-store",
        signal: upstreamSignal(request, path),
      },
      { logger: "frontend.proxy", requestId, client: request.signal },
    );
    const headers = filterHeaders(upstream.headers, RESPONSE_HEADERS);
    // `Headers` joins multiple Set-Cookie values; keep them separate.
    headers.delete("set-cookie");
    for (const cookie of upstream.headers.getSetCookie()) {
      headers.append("set-cookie", cookie);
    }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch (error) {
    if (body?.exceeded()) return tooLarge();
    if (body?.fragmented()) return tooFragmented();
    logFailure(request.method, requestId, error);
    return badGateway();
  }
}

/** No path or query: both may carry search text or identifiers. No error message either. */
function logFailure(method: string, requestId: string, error: unknown): void {
  const { exc_type, code } = errorFields(error);
  writeLine(
    formatLine({
      level: "ERROR",
      logger: "frontend.proxy",
      event: "backend request failed",
      correlationId: requestId,
      extra: { method, exc_type, code },
    }),
  );
}

async function proxy(request: Request, { params }: Context): Promise<Response> {
  const { path } = await params;
  const requestId = resolveRequestId(request.headers.get(REQUEST_ID_HEADER));
  const response = await forward(request, path, requestId);
  // The backend's answer echoes the ID; the proxy's own answers need it added.
  if (!response.headers.has(REQUEST_ID_HEADER)) {
    response.headers.set(REQUEST_ID_HEADER, requestId);
  }
  return response;
}

export {
  proxy as DELETE,
  proxy as GET,
  proxy as HEAD,
  proxy as PATCH,
  proxy as POST,
  proxy as PUT,
};
