import { describe, expect, it, vi } from "vitest";

import { failure, json, setup } from "./test-support";

describe("api client", () => {
  it("returns the typed 200 body and sends Accept", async () => {
    const { client, fetchMock, lastHeaders } = setup(() =>
      json({ ai_assistant: false }),
    );
    const flags = await client.get("/api/v1/config/public-flags");
    expect(flags.ai_assistant).toBe(false);
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "http://backend/api/v1/config/public-flags",
    );
    expect(lastHeaders().get("accept")).toBe("application/json");
  });

  it("evaluates a function base URL per request", async () => {
    let base = "http://one";
    const { client, fetchMock } = setup(() => json({ status: "ok" }), {
      baseUrl: () => base,
    });
    await client.get("/health/live");
    base = "http://two";
    await client.get("/health/live");
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      "http://one/health/live",
      "http://two/health/live",
    ]);
  });

  it("returns documented non-200 results such as readiness 503", async () => {
    const { client } = setup(() =>
      json({ status: "not_ready" }, { status: 503 }),
    );
    const result = await client.getResult("/health/ready", [200, 503]);
    expect(result).toEqual({
      status: 503,
      ok: false,
      data: { status: "not_ready" },
    });
  });

  it("still throws for statuses that were not listed", async () => {
    const { client } = setup(() =>
      json({ title: "Boom", code: "internal_error" }, { status: 500 }),
    );
    const error = await failure(client.getResult("/health/ready", [200, 503]));
    expect(error.status).toBe(500);
  });

  it("attaches the CSRF token on unsafe methods only", async () => {
    const { client, lastHeaders } = setup(() => json({}), {
      csrfToken: () => "tok-1",
      credentials: "same-origin",
    });
    await client.request("POST", "/api/v1/x", { body: { a: 1 } });
    expect(lastHeaders().get("x-csrf-token")).toBe("tok-1");
    expect(lastHeaders().get("content-type")).toBe("application/json");
    for (const method of ["PUT", "PATCH", "DELETE"] as const) {
      await client.request(method, "/api/v1/x");
      expect(lastHeaders().get("x-csrf-token")).toBe("tok-1");
    }
    await client.get("/health/live");
    expect(lastHeaders().get("x-csrf-token")).toBeNull();
  });

  it("sends no token without a provider and sets credentials", async () => {
    const { client, lastHeaders, lastInit } = setup(() => json({}), {
      credentials: "same-origin",
    });
    await client.request("POST", "/api/v1/x", { body: {} });
    expect(lastHeaders().get("x-csrf-token")).toBeNull();
    expect(lastInit().credentials).toBe("same-origin");
  });

  it("awaits an async token provider and sends fixed extra headers", async () => {
    const { client, lastHeaders } = setup(() => json({}), {
      csrfToken: async () => "async-tok",
      headers: { cookie: "eshop_session=abc" },
    });
    await client.request("POST", "/api/v1/x");
    expect(lastHeaders().get("x-csrf-token")).toBe("async-tok");
    expect(lastHeaders().get("cookie")).toBe("eshop_session=abc");
  });

  it("refreshes the token and retries an unsafe request once on csrf_failed", async () => {
    let calls = 0;
    const refresh = vi.fn(async () => "fresh");
    const { client, fetchMock, lastHeaders } = setup(
      () =>
        ++calls === 1
          ? json({ code: "csrf_failed" }, { status: 403 })
          : json({ ok: true }),
      { csrfToken: () => "stale", refreshCsrfToken: refresh },
    );
    await expect(client.request("POST", "/api/v1/x")).resolves.toEqual({
      ok: true,
    });
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(lastHeaders().get("x-csrf-token")).toBe("fresh");
  });

  it("does not retry other failures or when no fresh token is available", async () => {
    const refresh = vi.fn(async () => null);
    const forbidden = setup(
      () => json({ code: "forbidden" }, { status: 403 }),
      { refreshCsrfToken: refresh },
    );
    await failure(forbidden.client.request("POST", "/api/v1/x"));
    expect(refresh).not.toHaveBeenCalled();
    const noToken = setup(
      () => json({ code: "csrf_failed" }, { status: 403 }),
      {
        refreshCsrfToken: refresh,
      },
    );
    const error = await failure(noToken.client.request("POST", "/api/v1/x"));
    expect(error.code).toBe("csrf_failed");
    expect(noToken.fetchMock).toHaveBeenCalledTimes(1);
  });

  it("handles 204 mutation responses", async () => {
    const { client } = setup(() => new Response(null, { status: 204 }));
    await expect(
      client.request("DELETE", "/api/v1/x"),
    ).resolves.toBeUndefined();
  });
});

describe("api client file uploads", () => {
  it("sends a Blob as it is with its own content type", async () => {
    const { client, lastInit, lastHeaders } = setup(() => json({ ok: true }));
    const file = new Blob(["a,b\n1,2\n"], { type: "text/csv" });
    await client.request("POST", "/upload", { body: file });
    expect(lastInit().body).toBe(file);
    expect(lastHeaders().get("content-type")).toBe("text/csv");
  });

  it("still serializes other bodies as JSON", async () => {
    const { client, lastInit, lastHeaders } = setup(() => json({ ok: true }));
    await client.request("POST", "/x", { body: { a: 1 } });
    expect(lastInit().body).toBe('{"a":1}');
    expect(lastHeaders().get("content-type")).toBe("application/json");
  });
});
