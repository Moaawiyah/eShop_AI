// @vitest-environment node
import { channel } from "node:diagnostics_channel";
import dns from "node:dns";
import net from "node:net";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { newTrace, traceRead } from "./read-trace";
import { createServerApi } from "./server-client";
import { startTestBackend, type TestBackend } from "./test-backend";

let backend: TestBackend;
let written: string[];
const read = (timeoutMs = 200) =>
  createServerApi().get("/api/v1/categories", { timeoutMs });
const lines = () => written.map((line) => JSON.parse(line));
/** A name, as in the cluster: an IP address would need no lookup. */
const byName = (port: string) =>
  vi.stubEnv("BACKEND_INTERNAL_URL", `http://backend.test:${port}`);

type LookupDone = (
  error: Error | null,
  addresses?: dns.LookupAddress[],
) => void;
/** Replaces the name lookup of this process: no test asks a real name server. */
function lookup(answer: (done: LookupDone) => void) {
  const fake = (_: string, __: unknown, done: LookupDone) => answer(done);
  vi.spyOn(dns, "lookup").mockImplementation(fake as typeof dns.lookup);
}
const resolved = (done: LookupDone) =>
  done(null, [{ address: "127.0.0.1", family: 4 }]);

beforeEach(async () => {
  backend = await startTestBackend();
  written = [];
  byName(new URL(backend.url).port);
  vi.spyOn(process.stdout, "write").mockImplementation((chunk) => {
    written.push(String(chunk));
    return true;
  });
});

afterEach(async () => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  await backend.stop();
});

describe("a read that times out names the step it was in", () => {
  it("lookup: the name server does not answer", async () => {
    lookup(() => undefined);
    await expect(read()).rejects.toMatchObject({ code: "timeout" });
    expect(lines()).toMatchObject([
      { phase: "lookup", new_connection: true, timed_out: true },
    ]);
    expect(written[0]).not.toContain("backend.test");
  });

  it("connect: the connection is never accepted", async () => {
    lookup(resolved);
    // The packet that opens the connection is lost: the attempt neither succeeds nor fails.
    const connect = net.Socket.prototype.connect;
    vi.spyOn(net.Socket.prototype, "connect").mockImplementation(function (
      this: net.Socket,
      ...args: unknown[]
    ) {
      this.once("lookup", () => (this.emit = () => true));
      return Reflect.apply(connect, this, args) as net.Socket;
    });
    await expect(read()).rejects.toMatchObject({ code: "timeout" });
    expect(lines()).toMatchObject([
      { phase: "connect", new_connection: true, timed_out: true },
    ]);
    expect(backend.requests).toEqual([]);
  });

  it("answer: the request is sent on a new connection", async () => {
    lookup(resolved);
    backend.use(() => undefined);
    await expect(read()).rejects.toMatchObject({ code: "timeout" });
    expect(lines()).toMatchObject([
      { phase: "answer", new_connection: true, timed_out: true },
    ]);
  });

  it("answer: the request is sent on a kept-alive connection", async () => {
    lookup(resolved);
    await read();
    await backend.settle();
    backend.use(() => undefined);
    await expect(read()).rejects.toMatchObject({ code: "timeout" });
    expect(lines()).toMatchObject([
      { phase: "answer", new_connection: false, timed_out: true },
    ]);
  });
});

describe("a read that fails at once names the step as well", () => {
  it("lookup: no such name", async () => {
    const error = Object.assign(new Error("x"), { code: "ENOTFOUND" });
    lookup((done) => done(error));
    await expect(read()).rejects.toMatchObject({ code: "network_error" });
    expect(lines()).toMatchObject([{ phase: "lookup", code: "ENOTFOUND" }]);
  });

  it("connect: refused", async () => {
    lookup(resolved);
    const closed = await startTestBackend();
    await closed.stop();
    byName(new URL(closed.url).port);
    await expect(read()).rejects.toMatchObject({ code: "network_error" });
    expect(lines()).toMatchObject([
      { phase: "connect", code: "ECONNREFUSED", timed_out: false },
    ]);
  });
});

it("reads at the same time keep their own step", async () => {
  lookup(resolved);
  backend.use((request, response) => {
    if (request.url?.includes("products")) return;
    response.writeHead(200, { "content-type": "application/json" });
    response.write("{");
  });
  const products = createServerApi().get("/api/v1/products", {
    timeoutMs: 200,
  });
  await Promise.allSettled([read(), products]);
  const phases = lines().map(({ endpoint, phase }) => [endpoint, phase]);
  expect(Object.fromEntries(phases)).toEqual({
    "/api/v1/categories": "body",
    "/api/v1/products": "answer",
  });
});

it("a request sent while another read's event is handled counts for its own read", async () => {
  const [mine, other] = [newTrace(), newTrace()];
  const request = {};
  await traceRead(mine, async () =>
    channel("undici:request:create").publish({ request }),
  );
  await traceRead(other, async () =>
    channel("undici:client:sendHeaders").publish({ request }),
  );
  expect([mine.phase, other.phase]).toEqual(["answer", "queued"]);
});
