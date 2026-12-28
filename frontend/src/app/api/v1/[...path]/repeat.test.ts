// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { startTestBackend, type TestBackend } from "@/lib/api/test-backend";

import { DELETE, GET, HEAD, PATCH, POST, PUT } from "./route";

const handlers = { DELETE, GET, HEAD, PATCH, POST, PUT };
let backend: TestBackend;
let written: string[];

const call = (method: keyof typeof handlers, init: RequestInit = {}) =>
  handlers[method](
    new Request("http://web/api/v1/orders?q=my+secret", {
      method,
      headers: { "x-request-id": "request-id-1", cookie: "sid=abcdef" },
      ...init,
    }),
    { params: Promise.resolve({ path: ["orders"] }) },
  );
const logs = () => written.map((line) => JSON.parse(line));
/** One answered request, so the next one finds a kept-alive connection that is free again. */
async function warm() {
  await (await call("GET")).text();
  await backend.settle();
  backend.requests.length = 0;
}

beforeEach(async () => {
  backend = await startTestBackend();
  written = [];
  vi.stubEnv("BACKEND_INTERNAL_URL", backend.url);
  vi.spyOn(process.stdout, "write").mockImplementation((chunk) => {
    written.push(String(chunk));
    return true;
  });
  await warm();
});

afterEach(async () => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  await backend.stop();
});

/** The proxy's time limits run 20 times faster (10 s become 500 ms). */
function fasterTimeouts() {
  const real = AbortSignal.timeout.bind(AbortSignal);
  return vi
    .spyOn(AbortSignal, "timeout")
    .mockImplementation((ms) => real(ms / 20));
}

describe("API proxy when the backend closes a kept-alive connection", () => {
  it.each(["GET", "HEAD"] as const)("%s is repeated once", async (method) => {
    backend.closeNext(1);
    const response = await call(method);
    expect(response.status).toBe(200);
    expect(await response.text()).toBe(method === "GET" ? '{"items":[]}' : "");
    expect(backend.requests).toEqual([
      { method, id: "request-id-1", reused: true },
      { method, id: "request-id-1", reused: false },
    ]);
    expect(logs()).toEqual([
      expect.objectContaining({
        level: "INFO",
        logger: "frontend.proxy",
        event: "backend read repeated",
        correlation_id: "request-id-1",
        method,
        code: "UND_ERR_SOCKET",
      }),
    ]);
    expect(written[0]).not.toMatch(/secret|orders|abcdef|127\.0/);
  });

  it("GET recovers when all idle connections end at once", async () => {
    backend.use((request, response) =>
      setTimeout(() => backend.ok(request, response), 50),
    );
    const many = () =>
      Promise.all(Array.from({ length: 8 }, () => call("GET")));
    await Promise.all((await many()).map((response) => response.text()));
    let ended = false;
    backend.use((request, response) => {
      if (ended) return backend.ok(request, response);
      ended = true;
      backend.closeAll();
    });
    const answers = await many();
    expect(answers.map(({ status }) => status)).toEqual(Array(8).fill(200));
  });

  it.each(["POST", "PUT", "PATCH", "DELETE"] as const)(
    "%s is sent exactly once and answers 502",
    async (method) => {
      backend.closeNext(1);
      const response = await call(method, { body: '{"a":1}' });
      expect(response.status).toBe(502);
      expect(backend.requests).toHaveLength(1);
      expect(backend.requests[0]).toMatchObject({ method, reused: true });
      expect(logs().map(({ level }) => level)).toEqual(["ERROR"]);
    },
  );

  it("POST without a body is not repeated either", async () => {
    backend.closeNext(1);
    expect((await call("POST")).status).toBe(502);
    expect(backend.requests).toHaveLength(1);
  });

  it("a second failure answers 502 after two attempts", async () => {
    backend.closeNext(5);
    expect((await call("GET")).status).toBe(502);
    expect(backend.requests).toHaveLength(2);
    expect(logs().map(({ level }) => level)).toEqual(["INFO", "ERROR"]);
  });

  it("does not repeat a timeout", async () => {
    fasterTimeouts();
    backend.use(() => undefined);
    expect((await call("GET")).status).toBe(502);
    expect(backend.requests).toHaveLength(1);
  });

  it("keeps one time limit for both attempts", async () => {
    const timeouts = fasterTimeouts();
    let first = true;
    backend.use(({ socket }) => {
      if (first) setTimeout(() => socket.destroy(), 300);
      first = false;
    });
    const start = performance.now();
    expect((await call("GET")).status).toBe(502);
    expect(performance.now() - start).toBeLessThan(750); // 300 + 500 with a limit of its own
    expect(backend.requests).toHaveLength(2);
    expect(timeouts).toHaveBeenCalledTimes(1);
  });

  it("does not repeat for a client that has gone away", async () => {
    const client = new AbortController();
    backend.use(({ socket }) => {
      client.abort();
      socket.destroy();
    });
    expect((await call("GET", { signal: client.signal })).status).toBe(502);
    expect(backend.requests).toHaveLength(1);
  });

  it("does not repeat once the answer has begun", async () => {
    backend.use((_, response) => {
      response.writeHead(200, { "content-length": "100" });
      response.write("part");
      setTimeout(() => response.destroy(), 20);
    });
    const response = await call("GET");
    expect(response.status).toBe(200);
    await expect(response.text()).rejects.toThrow();
    expect(backend.requests).toHaveLength(1);
  });
});
