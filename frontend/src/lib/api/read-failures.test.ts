// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MAX_LINES, WINDOW_MS } from "./read-failures";
import { createServerApi } from "./server-client";
import { startTestBackend, type TestBackend } from "./test-backend";

const REQUEST_ID = Symbol.for("eshop.requestId");
let backend: TestBackend;
let written: string[];
const logs = () => written.map((line) => JSON.parse(line));
const failures = () =>
  logs().filter(({ event }) => event === "backend read failed");
const api = createServerApi({
  getAll: () => [{ name: "sid", value: "abcdef" }],
});
const product = (timeoutMs?: number) =>
  api.get("/api/v1/products/{slug}", { path: { slug: "my-phone" }, timeoutMs });
const problem = (status: number, code: string) =>
  backend.use((_, response) => {
    response.writeHead(status, { "content-type": "application/problem+json" });
    response.end(JSON.stringify({ code, title: "t", detail: "my-phone" }));
  });

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  backend = await startTestBackend();
  written = [];
  vi.stubEnv("BACKEND_INTERNAL_URL", backend.url);
  vi.spyOn(process.stdout, "write").mockImplementation((chunk) => {
    written.push(String(chunk));
    return true;
  });
  Object.assign(globalThis, { [REQUEST_ID]: () => "request-id-1" });
});

afterEach(async () => {
  vi.advanceTimersByTime(WINDOW_MS); // the next test starts with a new interval
  vi.useRealTimers();
  Reflect.deleteProperty(globalThis, REQUEST_ID);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  await backend.stop();
});

describe("a failed page read is logged", () => {
  it("with its endpoint, error, time-out, repeat and request ID only", async () => {
    backend.use(({ socket }) => socket.destroy());
    await expect(product()).rejects.toMatchObject({ code: "network_error" });
    expect(failures()).toEqual([
      {
        timestamp: expect.any(String),
        level: "ERROR",
        service: "eshop-frontend",
        logger: "frontend.pages",
        event: "backend read failed",
        correlation_id: "request-id-1",
        method: "GET",
        endpoint: "/api/v1/products/{slug}",
        exc_type: "TypeError",
        code: "UND_ERR_SOCKET",
        phase: "answer",
        new_connection: true,
        timed_out: false,
        repeated: true,
      },
    ]);
    expect(written.join("")).not.toMatch(/my-phone|abcdef|127\.0/);
  });

  it("when no answer comes in time", async () => {
    backend.use(() => undefined);
    await expect(product(50)).rejects.toMatchObject({ code: "timeout" });
    expect(failures()).toMatchObject([
      {
        exc_type: "TimeoutError",
        phase: "answer",
        timed_out: true,
        repeated: false,
      },
    ]);
  });

  it("when the time runs out in the middle of the answer", async () => {
    backend.use((_, response) => {
      response.writeHead(200, { "content-type": "application/json" });
      response.write('{"items":');
    });
    await expect(product(100)).rejects.toMatchObject({
      code: "invalid_response",
    });
    expect(failures()).toMatchObject([
      { status: 200, phase: "body", timed_out: true },
    ]);
  });

  it("when the connection breaks in the middle of a repeated read", async () => {
    let first = true;
    backend.use((request, response) => {
      if (first) {
        first = false;
        return request.socket.destroy();
      }
      response.writeHead(200, { "content-type": "application/json" });
      response.write('{"items":', () => request.socket.destroy());
    });
    await expect(product()).rejects.toMatchObject({ code: "invalid_response" });
    expect(failures()).toMatchObject([
      {
        status: 200,
        code: "UND_ERR_SOCKET",
        phase: "body",
        timed_out: false,
        repeated: true,
      },
    ]);
  });

  it.each([
    [500, "internal_error"],
    [503, "service_unavailable"],
    [429, "rate_limited"],
  ])("when the backend answers %i", async (status, code) => {
    problem(status, code);
    await expect(product()).rejects.toMatchObject({ status });
    expect(failures()).toMatchObject([
      { status, code, exc_type: "ApiError", repeated: false },
    ]);
    expect(failures()[0]).not.toHaveProperty("phase");
  });

  it("when the answer is not JSON", async () => {
    backend.use((_, response) => response.end("<html>my-phone"));
    await expect(product()).rejects.toMatchObject({ status: 200 });
    expect(failures()).toMatchObject([
      { status: 200, exc_type: "SyntaxError" },
    ]);
  });
});

describe("not a failed page read", () => {
  it.each([401, 403, 404, 422])("the ordinary answer %i", async (status) => {
    problem(status, "not_found");
    await expect(product()).rejects.toMatchObject({ status });
    expect(written).toEqual([]);
  });

  it("a documented status, a success or a cancelled read", async () => {
    problem(503, "not_ready");
    await api.getResult("/health/ready", [200, 503]);
    backend.use(backend.ok);
    await product();
    const signal = AbortSignal.abort();
    await expect(
      api.get("/api/v1/categories", { signal }),
    ).rejects.toBeDefined();
    expect(written).toEqual([]);
  });

  it("a read that Next.js postpones while prerendering", async () => {
    const postponed = Object.assign(new Error("x"), {
      digest: "HANGING_PROMISE_REJECTION",
    });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(postponed));
    await expect(product()).rejects.toBeDefined();
    vi.unstubAllGlobals();
    expect(written).toEqual([]);
  });
});

describe("during an outage", () => {
  it("writes a limited number of lines and then the count of the others", async () => {
    problem(500, "internal_error");
    const outage = (count: number) =>
      Promise.allSettled(Array.from({ length: count }, () => product()));
    await outage(MAX_LINES + 7);
    expect(written).toHaveLength(MAX_LINES);
    vi.advanceTimersByTime(WINDOW_MS);
    expect(logs().at(-1)).toMatchObject({
      level: "ERROR",
      logger: "frontend.pages",
      event: "backend read failures not logged",
      correlation_id: null,
      count: 7,
    });
    await outage(1);
    expect(written).toHaveLength(MAX_LINES + 2);
    vi.advanceTimersByTime(WINDOW_MS);
    expect(written).toHaveLength(MAX_LINES + 2);
  });
});
