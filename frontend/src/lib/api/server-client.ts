import "server-only";

import { cookies } from "next/headers";

import { getServerConfig } from "@/lib/config/server";

import { createApiClient } from "./client";

type CookieSource = {
  getAll(): readonly { name: string; value: string }[];
};

/** The `Cookie` request header for the cookies of the incoming request. */
export function cookieHeader(source: CookieSource): string {
  return source
    .getAll()
    .map(({ name, value }) => `${name}=${encodeURIComponent(value)}`)
    .join("; ");
}

/**
 * Client for server components: calls the backend's internal URL (read at
 * request time). With a cookie source, the incoming request's cookies are
 * forwarded so the backend can identify the session (authenticated server-side
 * rendering). Use it for reads: server components cannot set cookies, so
 * session-creating calls such as `GET /auth/csrf` belong in the browser.
 */
export function createServerApi(source?: CookieSource) {
  const cookie = source ? cookieHeader(source) : "";
  return createApiClient({
    baseUrl: () => getServerConfig().backendInternalUrl,
    headers: cookie ? { cookie } : undefined,
  });
}

/** Public calls only: forwards no cookies. */
export const serverApi = createServerApi();

/** Authenticated calls on behalf of the current request: `(await serverApiForRequest())`. */
export async function serverApiForRequest() {
  return createServerApi(await cookies());
}
