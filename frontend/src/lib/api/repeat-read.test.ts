// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchRepeatingReads } from "./repeat-read";
import { createServerApi } from "./server-client";
import { startTestBackend } from "./test-backend";

const failure = (cause: unknown) => new TypeError("fetch failed", { cause });
const coded = (code: string, cause?: unknown) =>
  Object.assign(new Error("x", { cause }), { code });

beforeEach(() => {
  vi.spyOn(process.stdout, "write").mockImplementation(() => true);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("which failures repeat a read", () => {
  const attempts = async (error: unknown, init?: RequestInit) => {
    const fetchMock = vi.fn<typeof fetch>().mockRejectedValue(error);
    vi.stubGlobal("fetch", fetchMock);
    const sent = fetchRepeatingReads("http://b/", init, { logger: "test" });
    await expect(sent).rejects.toBe(error);
    return fetchMock.mock.calls.length;
  };

  it.each([
    ["UND_ERR_SOCKET", failure(coded("UND_ERR_SOCKET"))],
    ["ECONNRESET", failure(coded("ECONNRESET"))],
    ["EPIPE", failure(coded("EPIPE"))],
    ["a nested cause", failure(coded("OTHER", coded("ECONNRESET")))],
  ])("%s does", async (_, error) => {
    expect(await attempts(error)).toBe(2);
  });

  const circular = new Error("x");
  circular.cause = circular;
  it.each([
    ["a refused connection", failure(coded("ECONNREFUSED"))],
    ["a DNS failure", failure(coded("ENOTFOUND"))],
    ["a temporary DNS failure", failure(coded("EAI_AGAIN"))],
    ["a connect timeout", failure(coded("UND_ERR_CONNECT_TIMEOUT"))],
    ["a header timeout", failure(coded("UND_ERR_HEADERS_TIMEOUT"))],
    ["an abort", new DOMException("x", "AbortError")],
    ["an error without a code", failure(undefined)],
    ["a circular cause", circular],
    ["a thrown string", "ECONNRESET"],
  ])("%s does not", async (_, error) => {
    expect(await attempts(error)).toBe(1);
  });

  it("nothing is repeated after the time limit", async () => {
    const signal = AbortSignal.abort();
    expect(await attempts(failure(coded("ECONNRESET")), { signal })).toBe(1);
  });
});

describe("page reads on a kept-alive connection that the backend closes", () => {
  it("recover, and mutations are sent once", async () => {
    const backend = await startTestBackend();
    try {
      vi.stubEnv("BACKEND_INTERNAL_URL", backend.url);
      const api = createServerApi();
      await api.get("/api/v1/categories");
      await backend.settle();
      backend.closeNext(1);
      expect(await api.get("/api/v1/categories")).toEqual({ items: [] });
      expect(backend.requests.map(({ reused }) => reused)).toEqual([
        false,
        true,
        false,
      ]);
      backend.closeNext(1);
      await expect(api.request("POST", "/api/v1/x")).rejects.toMatchObject({
        code: "network_error",
      });
      expect(backend.requests).toHaveLength(4);
    } finally {
      await backend.stop();
    }
  });
});
