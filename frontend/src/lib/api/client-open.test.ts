import { describe, expect, it, vi } from "vitest";

import { failure, json, setup } from "./test-support";

describe("api client `open` (streamed bodies)", () => {
  it("returns the successful response unread, with the CSRF token and request headers", async () => {
    const { client, lastHeaders, lastInit } = setup(
      () =>
        new Response("event: x\n\n", {
          headers: { "Content-Type": "text/event-stream" },
        }),
      { csrfToken: () => "tok" },
    );
    const response = await client.open("POST", "/api/v1/stream", {
      body: { a: 1 },
      headers: { Accept: "text/event-stream" },
    });
    expect(response.bodyUsed).toBe(false);
    expect(await response.text()).toBe("event: x\n\n");
    expect(lastHeaders().get("accept")).toBe("text/event-stream");
    expect(lastHeaders().get("x-csrf-token")).toBe("tok");
    expect(lastInit().method).toBe("POST");
    expect(lastInit().body).toBe('{"a":1}');
  });

  it("refreshes the CSRF token once after csrf_failed and retries", async () => {
    let calls = 0;
    const refresh = vi.fn(async () => "fresh");
    const { client, fetchMock, lastHeaders } = setup(
      () =>
        ++calls === 1
          ? json(
              { code: "csrf_failed" },
              { status: 403 },
              "application/problem+json",
            )
          : new Response("ok"),
      { csrfToken: () => "stale", refreshCsrfToken: refresh },
    );
    await client.open("POST", "/api/v1/stream");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(lastHeaders().get("x-csrf-token")).toBe("fresh");
  });

  it("throws a normalized ApiError for a failed status, with its Retry-After", async () => {
    const { client } = setup(() =>
      json(
        { code: "rate_limited", title: "Too many" },
        { status: 429, headers: { "Retry-After": "12" } },
        "application/problem+json",
      ),
    );
    const error = await failure(client.open("POST", "/api/v1/stream"));
    expect([error.status, error.code, error.retryAfterSeconds]).toEqual([
      429,
      "rate_limited",
      12,
    ]);
  });

  it("reports an unreachable service as a network error", async () => {
    const { client } = setup(() => {
      throw new TypeError("Failed to fetch");
    });
    expect((await failure(client.open("POST", "/api/v1/stream"))).code).toBe(
      "network_error",
    );
  });

  it("lets a caller's abort through as an abort, not as an API failure", async () => {
    const controller = new AbortController();
    const { client } = setup(() => {
      controller.abort();
      throw new DOMException("aborted", "AbortError");
    });
    await expect(
      client.open("POST", "/api/v1/stream", { signal: controller.signal }),
    ).rejects.toMatchObject({ name: "AbortError" });
  });
});
