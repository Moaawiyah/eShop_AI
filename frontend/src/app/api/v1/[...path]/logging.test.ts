import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GET, POST } from "./route";

const fetchMock = vi.fn<typeof fetch>();
let written: string[] = [];

const context = (...path: string[]) => ({
  params: Promise.resolve({ path }),
});
const call = (headers: Record<string, string> = {}) =>
  GET(
    new Request("http://web/api/v1/products?q=my+secret+search", { headers }),
    context("products"),
  );
const sentId = () =>
  new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get("x-request-id");

beforeEach(() => {
  written = [];
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://backend:8000");
  vi.spyOn(process.stdout, "write").mockImplementation((chunk) => {
    written.push(String(chunk));
    return true;
  });
});

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("API proxy correlation ID and logs", () => {
  it("forwards a well-formed incoming request ID", async () => {
    fetchMock.mockResolvedValue(Response.json({}));
    const response = await call({ "x-request-id": "abc.DEF_123-xyz" });
    expect(sentId()).toBe("abc.DEF_123-xyz");
    expect(response.headers.get("x-request-id")).toBe("abc.DEF_123-xyz");
    expect(written).toEqual([]);
  });

  it.each(["short", "a".repeat(65), "has space 123", "one-valid-id, two"])(
    "replaces the malformed request ID %j",
    async (value) => {
      fetchMock.mockResolvedValue(Response.json({}));
      await call({ "x-request-id": value });
      expect(sentId()).toMatch(/^[0-9a-f]{32}$/);
    },
  );

  it("logs a failed backend call as one JSON line with the same ID", async () => {
    const cause = Object.assign(new Error("connect 10.0.0.1 me@example.com"), {
      code: "ECONNREFUSED",
    });
    fetchMock.mockRejectedValue(new TypeError("fetch failed", { cause }));
    const response = await call({ cookie: "eshop_session=abcdef" });
    expect(response.status).toBe(502);
    const id = sentId();
    expect(response.headers.get("x-request-id")).toBe(id);
    expect(written).toHaveLength(1);
    expect(written[0]?.endsWith("\n")).toBe(true);
    expect(JSON.parse(written[0] ?? "")).toMatchObject({
      level: "ERROR",
      service: "eshop-frontend",
      logger: "frontend.proxy",
      event: "backend request failed",
      correlation_id: id,
      method: "GET",
      exc_type: "TypeError",
      code: "ECONNREFUSED",
    });
    expect(written[0]).not.toMatch(
      /secret|example\.com|10\.0\.0\.1|abcdef|products/,
    );
  });

  it("answers 502 even when the log cannot be written", async () => {
    vi.mocked(process.stdout.write).mockImplementation(() => {
      throw new Error("EAGAIN");
    });
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    expect((await call()).status).toBe(502);
  });

  it("gives a refused request an ID as well", async () => {
    const response = await POST(
      new Request("http://web/api/v1/x", { method: "POST" }),
      context(".."),
    );
    expect(response.status).toBe(400);
    expect(response.headers.get("x-request-id")).toMatch(/^[0-9a-f]{32}$/);
  });
});
