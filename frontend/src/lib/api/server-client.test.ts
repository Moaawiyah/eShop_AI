import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { incoming } = vi.hoisted(() => ({
  incoming: { headers: new Headers() },
}));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    getAll: () => [{ name: "eshop_session", value: "tok" }],
  }),
  headers: async () => incoming.headers,
}));

import {
  cookieHeader,
  createServerApi,
  serverApiForVisitor,
} from "./server-client";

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

describe("calls limited per visitor", () => {
  const sent = async (headers: Record<string, string>) => {
    incoming.headers = new Headers(headers);
    await (await serverApiForVisitor()).get("/api/v1/categories");
    return new Headers(fetchMock.mock.calls.at(-1)?.[1]?.headers);
  };

  it("send each visitor's own resolved address", async () => {
    const first = await sent({ "x-forwarded-for": "198.51.100.7" });
    const second = await sent({ "x-forwarded-for": "2001:db8::2" });
    expect(first.get("x-forwarded-for")).toBe("198.51.100.7");
    expect(second.get("x-forwarded-for")).toBe("2001:db8::2");
  });

  it("send no cookie and none of the other address headers", async () => {
    const headers = await sent({
      "x-forwarded-for": "198.51.100.7",
      "x-real-ip": "203.0.113.9",
      forwarded: "for=203.0.113.9",
      cookie: "eshop_session=tok",
    });
    for (const name of ["x-real-ip", "forwarded", "cookie"]) {
      expect(headers.has(name)).toBe(false);
    }
  });

  it("send no address at all rather than an ambiguous one", async () => {
    const chain = await sent({
      "x-forwarded-for": "203.0.113.9, 198.51.100.7",
    });
    expect(chain.has("x-forwarded-for")).toBe(false);
    expect((await sent({})).has("x-forwarded-for")).toBe(false);
  });

  it("sends the current request ID to the backend, and none outside a request", async () => {
    const key = Symbol.for("eshop.requestId");
    const api = createServerApi();
    await api.get("/api/v1/categories");
    Object.assign(globalThis, { [key]: () => "page-request-id" });
    await api.get("/api/v1/categories");
    await (await serverApiForVisitor()).get("/api/v1/categories");
    const sent = fetchMock.mock.calls.map((call) =>
      new Headers(call[1]?.headers).get("x-request-id"),
    );
    expect(sent).toEqual([null, "page-request-id", "page-request-id"]);
    delete (globalThis as { [key: symbol]: unknown })[key];
  });
});
