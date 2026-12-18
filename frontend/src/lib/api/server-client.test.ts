import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { cookieHeader, createServerApi } from "./server-client";

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://backend:8000");
  fetchMock.mockImplementation(async () => Response.json({ items: [] }));
});

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const store = (cookies: Record<string, string>) => ({
  getAll: () =>
    Object.entries(cookies).map(([name, value]) => ({ name, value })),
});

describe("server API client", () => {
  it("builds a Cookie header from the incoming cookies", () => {
    expect(cookieHeader(store({ a: "1", eshop_session: "tok_en-1" }))).toBe(
      "a=1; eshop_session=tok_en-1",
    );
    expect(cookieHeader(store({ a: "x y;z" }))).toBe("a=x%20y%3Bz");
    expect(cookieHeader(store({}))).toBe("");
  });

  it("forwards the incoming cookies to the backend", async () => {
    const api = createServerApi(store({ eshop_session: "tok" }));
    await api.get("/api/v1/categories");
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("http://backend:8000/api/v1/categories");
    expect(new Headers(init?.headers).get("cookie")).toBe("eshop_session=tok");
  });

  it("sends no Cookie header for public calls", async () => {
    await createServerApi().get("/api/v1/categories");
    expect(
      new Headers(fetchMock.mock.calls[0]?.[1]?.headers).has("cookie"),
    ).toBe(false);
    await createServerApi(store({})).get("/api/v1/categories");
    expect(
      new Headers(fetchMock.mock.calls[1]?.[1]?.headers).has("cookie"),
    ).toBe(false);
  });

  it("the public client sends no cookie, request id or credentials (shared cache entries)", async () => {
    const { serverApi } = await import("./server-client");
    await serverApi.get("/api/v1/categories");
    const [, init] = fetchMock.mock.calls[0] ?? [];
    const headers = new Headers(init?.headers);
    expect(headers.has("cookie")).toBe(false);
    expect(headers.has("x-request-id")).toBe(false);
    expect(init?.credentials).toBeUndefined();
  });
});
