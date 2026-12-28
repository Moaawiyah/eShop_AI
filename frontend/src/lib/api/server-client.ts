import "server-only";

import { cookies, headers } from "next/headers";

import { getServerConfig } from "@/lib/config/server";

import {
  currentRequestId,
  REQUEST_ID_HEADER,
} from "../../../server/request-id.cjs";

import { createApiClient, type ApiClientOptions } from "./client";
import { loggingFailure } from "./read-failures";
import { fetchRepeatingReads } from "./repeat-read";
import { visitorAddress } from "./visitor-address";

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
 * Adds the ID of the request being served, so the backend logs the same one, and repeats a read
 * whose connection the backend closed.
 */
const fetchFromBackend: ApiClientOptions["fetch"] = (url, init) => {
  const requestId = currentRequestId();
  const context = { logger: "frontend.pages", requestId };
  if (!requestId) return fetchRepeatingReads(url, init, context);
  const headers = new Headers(init?.headers);
  headers.set(REQUEST_ID_HEADER, requestId);
  return fetchRepeatingReads(url, { ...init, headers }, context);
};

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
    fetch: fetchFromBackend,
    aroundRead: loggingFailure,
    headers: cookie ? { cookie } : undefined,
  });
}

/** Public calls only: forwards no cookies. */
export const serverApi = createServerApi();

/** Authenticated calls on behalf of the current request: `(await serverApiForRequest())`. */
export async function serverApiForRequest() {
  return createServerApi(await cookies());
}

/**
 * Public calls the backend rate-limits per visitor (search): forwards the visitor's resolved
 * address and no cookies. Without it every visitor would share this server's quota. Never use it
 * inside `"use cache"`: the request headers are not available there and must not reach the cache.
 */
export async function serverApiForVisitor() {
  const address = visitorAddress(await headers());
  return createApiClient({
    baseUrl: () => getServerConfig().backendInternalUrl,
    fetch: fetchFromBackend,
    aroundRead: loggingFailure,
    headers: address ? { "x-forwarded-for": address } : undefined,
  });
}
