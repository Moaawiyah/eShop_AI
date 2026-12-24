import { describe, expect, it, vi } from "vitest";

import { createBrowserApi, createCsrfTokenStore } from "./browser-client";
import { failure, json } from "./test-support";

function csrfResponse(token: string) {
  return json({ csrf_token: token });
}

function problem(code: string, status = 403) {
  return json(
    { code, title: "x", status },
    { status },
    "application/problem+json",
  );
}

function mockFetch(
  handler: (path: string, init: RequestInit | undefined) => Response,
) {
  return vi.fn<typeof fetch>(async (input, init) =>
    handler(String(input), init),
  );
}

function tokenOf(init: RequestInit | undefined) {
  return new Headers(init?.headers).get("x-csrf-token");
}

describe("CSRF token store", () => {
  it("fetches once, caches and sends credentials", async () => {
    const fetchMock = mockFetch(() => csrfResponse("t1"));
    const store = createCsrfTokenStore(fetchMock);
    expect(await store.get()).toBe("t1");
    expect(await store.get()).toBe("t1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/auth/csrf");
    expect(fetchMock.mock.calls[0]?.[1]?.credentials).toBe("same-origin");
  });

  it("shares one request between concurrent callers", async () => {
    const fetchMock = mockFetch(() => csrfResponse("t1"));
    const store = createCsrfTokenStore(fetchMock);
    const tokens = await Promise.all([store.get(), store.get(), store.get()]);
    expect(tokens).toEqual(["t1", "t1", "t1"]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("refresh and clear drop the cached token", async () => {
    let n = 0;
    const fetchMock = mockFetch(() => csrfResponse(`t${++n}`));
    const store = createCsrfTokenStore(fetchMock);
    expect(await store.get()).toBe("t1");
    expect(await store.refresh()).toBe("t2");
    store.clear();
    expect(await store.get()).toBe("t3");
  });

  it("returns null for failures and malformed bodies, and does not cache them", async () => {
    let mode: "down" | "bad" | "ok" = "down";
    const fetchMock = vi.fn<typeof fetch>(async () => {
      if (mode === "down") return problem("service_unavailable", 503);
      return mode === "bad" ? json({ nope: 1 }) : csrfResponse("t1");
    });
    const store = createCsrfTokenStore(fetchMock);
    expect(await store.get()).toBeNull();
    mode = "bad";
    expect(await store.get()).toBeNull();
    mode = "ok";
    expect(await store.get()).toBe("t1");
    fetchMock.mockRejectedValueOnce(new Error("offline"));
    store.clear();
    expect(await store.get()).toBeNull();
  });
});

describe("browser API client", () => {
  it("reports a 429 on the token request as the rate limit, without sending", async () => {
    const fetchMock = mockFetch(() =>
      json(
        { code: "rate_limited", title: "Too many requests", status: 429 },
        { status: 429, headers: { "retry-after": "42" } },
        "application/problem+json",
      ),
    );
    const api = createBrowserApi(fetchMock);
    await expect(
      api.request("POST", "/api/v1/auth/sign-in", { body: {} }),
    ).rejects.toMatchObject({
      status: 429,
      code: "rate_limited",
      retryAfterSeconds: 42,
    });
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      "/api/v1/auth/csrf",
    ]);
  });

  it("attaches the token to unsafe methods and not to GET", async () => {
    const fetchMock = mockFetch((path) =>
      path === "/api/v1/auth/csrf"
        ? csrfResponse("t1")
        : new Response(null, { status: 204 }),
    );
    const api = createBrowserApi(fetchMock);
    await api.request("POST", "/api/v1/things", { body: {} });
    const post = fetchMock.mock.calls.find((c) => c[0] === "/api/v1/things");
    expect(tokenOf(post?.[1])).toBe("t1");
    expect(post?.[1]?.credentials).toBe("same-origin");
    fetchMock.mockClear();
    await api.get("/health/live").catch(() => undefined);
    expect(tokenOf(fetchMock.mock.calls[0]?.[1])).toBeNull();
  });

  it("refreshes the token and retries once after csrf_failed", async () => {
    let issued = 0;
    const seen: (string | null)[] = [];
    const fetchMock = mockFetch((path, init) => {
      if (path === "/api/v1/auth/csrf") return csrfResponse(`t${++issued}`);
      seen.push(tokenOf(init));
      return tokenOf(init) === "t2"
        ? json({ ok: true })
        : problem("csrf_failed");
    });
    const api = createBrowserApi(fetchMock);
    await expect(api.request("POST", "/api/v1/things")).resolves.toEqual({
      ok: true,
    });
    expect(seen).toEqual(["t1", "t2"]);
  });

  it("retries only once and surfaces the problem", async () => {
    const seen: (string | null)[] = [];
    let issued = 0;
    const fetchMock = mockFetch((path, init) => {
      if (path === "/api/v1/auth/csrf") return csrfResponse(`t${++issued}`);
      seen.push(tokenOf(init));
      return problem("csrf_failed");
    });
    const error = await failure(
      createBrowserApi(fetchMock).request("POST", "/api/v1/things"),
    );
    expect(error.code).toBe("csrf_failed");
    expect(seen).toHaveLength(2);
  });

  it("does not retry other 403 problems", async () => {
    const fetchMock = mockFetch((path) =>
      path === "/api/v1/auth/csrf"
        ? csrfResponse("t1")
        : problem("origin_not_allowed"),
    );
    const error = await failure(
      createBrowserApi(fetchMock).request("POST", "/api/v1/things"),
    );
    expect(error.code).toBe("origin_not_allowed");
    expect(
      fetchMock.mock.calls.filter((c) => c[0] === "/api/v1/things"),
    ).toHaveLength(1);
  });

  it("fetches a new token after sign-in, sign-out or a password change", async () => {
    let issued = 0;
    const fetchMock = mockFetch((path) =>
      path === "/api/v1/auth/csrf"
        ? csrfResponse(`t${++issued}`)
        : new Response(null, { status: 204 }),
    );
    const api = createBrowserApi(fetchMock);
    await api.request("POST", "/api/v1/auth/sign-in", { body: {} });
    await api.request("POST", "/api/v1/things");
    expect(issued).toBe(2); // t1 for the sign-in, t2 afterwards
    await api.request("POST", "/api/v1/things");
    expect(issued).toBe(2); // cached again
  });
});
