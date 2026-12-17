import { expect, type APIRequestContext } from "@playwright/test";

import type { Customer } from "./env";
import { recordCookies, recordSecret } from "./leak-capture";

/**
 * An empty cookie jar. `playwright.request.newContext` inherits the project's `storageState`, so in
 * specs where the page is signed in as an administrator, other clients (customers) must opt out
 * explicitly; otherwise their sign-in would replace (and so revoke) the administrator's session.
 */
export const ANONYMOUS = { cookies: [], origins: [] };

/** Origin header the browser would send; a bare API context sends none. */
export function originOf(baseURL: string): string {
  return new URL(baseURL).origin;
}

/** Fetches a CSRF token (creating a guest session in the context's cookie jar). */
export async function csrfToken(request: APIRequestContext): Promise<string> {
  const response = await request.get("/api/v1/auth/csrf");
  expect(response.status()).toBe(200);
  const token = ((await response.json()) as { csrf_token: string }).csrf_token;
  recordSecret("csrf-token", token);
  recordCookies((await request.storageState()).cookies);
  return token;
}

/** POST with the CSRF token and Origin, like the browser client does. */
export async function post(
  request: APIRequestContext,
  baseURL: string,
  path: string,
  data?: unknown,
) {
  const token = await csrfToken(request);
  return request.post(path, {
    data,
    headers: { "x-csrf-token": token, origin: originOf(baseURL) },
  });
}

export async function registerViaApi(
  request: APIRequestContext,
  baseURL: string,
  customer: Customer,
): Promise<void> {
  const response = await post(request, baseURL, "/api/v1/auth/register", {
    email: customer.email,
    display_name: customer.name,
    password: customer.password,
  });
  expect(response.status()).toBe(202);
}

/** Signs in on the given context's cookie jar (use `context.request`). */
export async function signInViaApi(
  request: APIRequestContext,
  baseURL: string,
  customer: Customer,
): Promise<void> {
  const response = await post(request, baseURL, "/api/v1/auth/sign-in", {
    email: customer.email,
    password: customer.password,
  });
  expect(response.status()).toBe(200);
  recordCookies((await request.storageState()).cookies); // the rotated session
}
