import { createApiClient } from "./client";
import { ApiError, errorFromResponse } from "./errors";

const CSRF_PATH = "/api/v1/auth/csrf";
const CSRF_TIMEOUT_MS = 5_000;
/** Calls that replace the session (and so its CSRF token) on success. */
const SESSION_ROTATING =
  /^\/api\/v1\/auth\/(sign-in|sign-out|password|mfa\/verify)(\?|$)/;

type Fetch = typeof fetch;
const globalFetch: Fetch = (...args) => fetch(...args);

/**
 * Caches the session's CSRF token (ADR-0004). The token is fetched lazily from
 * `GET /api/v1/auth/csrf`, which also creates the guest session whose cookie
 * the browser stores. Concurrent callers share one request. A 429 (too many new
 * guest sessions) is thrown as the `ApiError` of the request that needed the token,
 * so forms show the usual rate-limit message with the wait.
 */
export function createCsrfTokenStore(fetchImpl: Fetch = globalFetch) {
  let cached: string | null = null;
  let pending: Promise<string | null> | null = null;

  async function fetchToken(): Promise<string | null> {
    try {
      const response = await fetchImpl(CSRF_PATH, {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
        cache: "no-store",
        signal: AbortSignal.timeout(CSRF_TIMEOUT_MS),
      });
      if (response.status === 429) throw await errorFromResponse(response);
      if (!response.ok) return null;
      const body: unknown = await response.json();
      const token =
        typeof body === "object" && body !== null && "csrf_token" in body
          ? body.csrf_token
          : null;
      cached = typeof token === "string" && token !== "" ? token : null;
      return cached;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      return null; // the unsafe request is sent without a token and fails visibly
    }
  }

  function load(): Promise<string | null> {
    pending ??= fetchToken().finally(() => {
      pending = null;
    });
    return pending;
  }

  return {
    get: async (): Promise<string | null> => cached ?? load(),
    /** Drops the cached token and fetches a new one. */
    refresh: (): Promise<string | null> => {
      cached = null;
      return load();
    },
    clear: (): void => {
      cached = null;
    },
  };
}

/**
 * Client for the browser: same-origin relative URLs, so `/api/v1/*` goes
 * through the Next.js proxy route. Unsafe requests carry `X-CSRF-Token`; one
 * `csrf_failed` response triggers a token refresh and a single retry.
 */
export function createBrowserApi(fetchImpl: Fetch = globalFetch) {
  const csrf = createCsrfTokenStore(fetchImpl);
  const rotatingFetch: Fetch = async (input, init) => {
    const response = await fetchImpl(input, init);
    if (
      response.ok &&
      typeof input === "string" &&
      SESSION_ROTATING.test(input)
    ) {
      csrf.clear(); // the session changed: the cached token is stale
    }
    return response;
  };
  return createApiClient({
    baseUrl: "",
    credentials: "same-origin",
    fetch: rotatingFetch,
    csrfToken: csrf.get,
    refreshCsrfToken: csrf.refresh,
  });
}

export const browserApi = createBrowserApi();
