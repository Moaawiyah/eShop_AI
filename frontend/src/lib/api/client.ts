import {
  errorFromResponse,
  invalidResponseError,
  networkError,
  timeoutError,
} from "./errors";
import { fillPath, toQueryString } from "./url";
import type {
  ApiResult,
  CsrfTokenProvider,
  CsrfTokenRefresher,
  DocumentedStatus,
  GetArgs,
  GetResponse,
  PathsWithGet,
  RequestOptions,
} from "./types";

export const DEFAULT_TIMEOUT_MS = 5_000;

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export type ApiClientOptions = {
  /** Base URL, or a function evaluated per request (runtime configuration). */
  baseUrl: string | (() => string);
  fetch?: (url: string, init: RequestInit) => Promise<Response>;
  /** Browser only: sends the session cookie to the same origin. */
  credentials?: RequestCredentials;
  /** Supplies the CSRF token for unsafe methods (sync or async). */
  csrfToken?: CsrfTokenProvider;
  /**
   * Fetches a fresh CSRF token. When an unsafe request fails with the problem
   * code `csrf_failed`, the client refreshes the token and retries once.
   */
  refreshCsrfToken?: CsrfTokenRefresher;
  /** Fixed extra request headers, e.g. the forwarded `cookie` on the server. */
  headers?: Readonly<Record<string, string>>;
  timeoutMs?: number;
  /** Runs every GET, from sending it to its parsed body; `endpoint` is the path template. */
  aroundRead?: <T>(endpoint: string, read: () => Promise<T>) => Promise<T>;
};

export type MutationRequest = RequestOptions & {
  body?: unknown;
  /** Extra headers for this request, e.g. `Idempotency-Key`. */
  headers?: Readonly<Record<string, string>>;
};

export type ApiClient = ReturnType<typeof createApiClient>;

export function isTimeout(error: unknown): boolean {
  // Structural: DOMException is not an `Error` instance in every runtime.
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    error.name === "TimeoutError"
  );
}

/**
 * The single typed API client core. Types come from the generated OpenAPI
 * schema; errors are normalized to `ApiError`. Isomorphic: it imports no
 * server-only module (see `server-client.ts` and `browser-client.ts`).
 */
export function createApiClient(options: ApiClientOptions) {
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;

  async function send(
    method: string,
    path: string,
    { body, signal, timeoutMs: timeout, headers: extra }: MutationRequest = {},
    tokenOverride?: string,
  ): Promise<Response> {
    const base =
      typeof options.baseUrl === "function"
        ? options.baseUrl()
        : options.baseUrl;
    const headers = new Headers({ Accept: "application/json" });
    for (const [name, value] of Object.entries(options.headers ?? {})) {
      headers.set(name, value);
    }
    for (const [name, value] of Object.entries(extra ?? {})) {
      headers.set(name, value);
    }
    // A Blob (a file upload) is sent as it is, with its own content type.
    const raw = body instanceof Blob;
    if (body !== undefined) {
      headers.set("Content-Type", raw ? body.type : "application/json");
    }
    if (UNSAFE_METHODS.has(method)) {
      const token = tokenOverride ?? (await options.csrfToken?.());
      if (token) headers.set("X-CSRF-Token", token);
    }
    const timeoutSignal = AbortSignal.timeout(timeout ?? timeoutMs);
    try {
      return await (options.fetch ?? fetch)(`${base}${path}`, {
        method,
        headers,
        body: raw
          ? body
          : body === undefined
            ? undefined
            : JSON.stringify(body),
        credentials: options.credentials,
        cache: "no-store",
        signal: signal
          ? AbortSignal.any([signal, timeoutSignal])
          : timeoutSignal,
      });
    } catch (error) {
      if (signal?.aborted) throw error; // caller cancelled: not an API failure
      throw isTimeout(error) ? timeoutError(error) : networkError(error);
    }
  }

  async function readJson<T>(response: Response): Promise<T> {
    try {
      return (await response.json()) as T; // typed by the OpenAPI schema
    } catch (error) {
      throw invalidResponseError(response.status, error);
    }
  }

  /** Sends a GET and reads its answer. */
  function read<T>(
    endpoint: string,
    target: string,
    request: RequestOptions | undefined,
    accept: (response: Response) => boolean,
    parse: (response: Response) => Promise<T>,
  ): Promise<T> {
    const run = async () => {
      const response = await send("GET", target, request);
      if (!accept(response)) throw await errorFromResponse(response);
      return parse(response);
    };
    return options.aroundRead ? options.aroundRead(endpoint, run) : run();
  }

  /** GET a path and return its typed 200 body; any other status throws. */
  async function get<P extends PathsWithGet>(
    path: P,
    ...[request]: GetArgs<P>
  ): Promise<GetResponse<P>> {
    const target =
      fillPath(path, request?.path as Record<string, string> | undefined) +
      toQueryString(request?.query as Record<string, never> | undefined);
    return read(
      path,
      target,
      request,
      (response) => response.ok,
      readJson<GetResponse<P>>,
    );
  }

  /**
   * GET where the listed statuses (documented with a JSON body, e.g. the 503
   * of `/health/ready`) are results rather than errors. Others still throw.
   */
  async function getResult<
    P extends PathsWithGet,
    S extends DocumentedStatus<P>,
  >(
    path: P,
    statuses: readonly S[],
    request?: RequestOptions,
  ): Promise<ApiResult<P, S>> {
    return read(
      path,
      path,
      request,
      ({ status }) => (statuses as readonly number[]).includes(status),
      async (response) => {
        const data = await readJson<unknown>(response);
        const { status, ok } = response;
        return { status, ok, data } as ApiResult<P, S>;
      },
    );
  }

  async function isCsrfFailure(response: Response): Promise<boolean> {
    if (response.status !== 403) return false;
    try {
      const body: unknown = await response.clone().json();
      return (
        typeof body === "object" &&
        body !== null &&
        "code" in body &&
        body.code === "csrf_failed"
      );
    } catch {
      return false;
    }
  }

  /**
   * Sends a mutation and returns the successful response unread, for bodies
   * that are consumed incrementally (server-sent events). Same CSRF handling
   * as `request`; any non-2xx status throws an `ApiError`. The timeout bounds
   * the whole body, so pass one that covers the longest stream.
   */
  async function open(
    method: "POST" | "PUT" | "PATCH" | "DELETE",
    path: string,
    init?: MutationRequest,
  ): Promise<Response> {
    let response = await send(method, path, init);
    if (options.refreshCsrfToken && (await isCsrfFailure(response))) {
      const token = await options.refreshCsrfToken(); // retry once with a fresh token
      if (token) response = await send(method, path, init, token);
    }
    if (!response.ok) throw await errorFromResponse(response);
    return response;
  }

  /** Untyped-path request for mutations; typed per endpoint when they exist. */
  async function request<T = unknown>(
    method: "POST" | "PUT" | "PATCH" | "DELETE",
    path: string,
    init?: MutationRequest,
  ): Promise<T> {
    const response = await open(method, path, init);
    if (response.status === 204) return undefined as T;
    return readJson<T>(response);
  }

  return { get, getResult, request, open };
}
