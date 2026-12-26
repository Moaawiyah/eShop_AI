// @vitest-environment node
import { createServer, type RequestListener, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FRAGMENT_RUN_CHUNKS, MAX_BODY_BYTES, MAX_UPLOAD_BYTES } from "./body";
import { POST } from "./route";

/** A real backend on a real socket: streaming cannot be judged against a mocked `fetch`. */
let server: Server;
let backend: RequestListener;
const UPLOAD = ["admin", "imports", "dry-runs"];

beforeEach(async () => {
  server = createServer((request, response) => backend(request, response));
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const { port } = server.address() as AddressInfo;
  vi.stubEnv("BACKEND_INTERNAL_URL", `http://127.0.0.1:${port}`);
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

afterEach(async () => {
  server.closeAllConnections();
  await new Promise((done) => server.close(done));
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

type Seen = { bytes: number; complete: boolean };

/** The backend reads the whole body, then answers 201; resolves when the request is over. */
function reading(): { first: Promise<void>; over: Promise<Seen> } {
  let started: () => void;
  let finished: (seen: Seen) => void;
  const first = new Promise<void>((done) => (started = done));
  const over = new Promise<Seen>((done) => (finished = done));
  backend = (request, response) => {
    let bytes = 0;
    request.on("data", (chunk: Buffer) => {
      bytes += chunk.length;
      started();
    });
    request.on("end", () => response.writeHead(201).end());
    request.on("error", () => undefined);
    request.on("close", () => finished({ bytes, complete: request.complete }));
  };
  return { first, over };
}

/** A body without `Content-Length` whose end the test controls. */
function open(initial: number) {
  let source!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      source = controller;
      controller.enqueue(new Uint8Array(initial));
    },
  });
  return { body, source };
}

function send(path: string[], body: BodyInit, headers?: HeadersInit) {
  const init = { method: "POST", body, headers, duplex: "half" };
  return POST(
    new Request(`http://web/api/v1/${path.join("/")}`, init as RequestInit),
    { params: Promise.resolve({ path }) },
  );
}

const ROUTES = [
  [["auth", "sign-in"], MAX_BODY_BYTES],
  [UPLOAD, MAX_UPLOAD_BYTES],
] as const;

describe.each(ROUTES)("proxy body of %j", (path, limit) => {
  it("answers 413 from Content-Length without calling the backend", async () => {
    const called = vi.fn();
    backend = called;
    const response = await send([...path], "x", {
      "content-length": String(limit + 1),
    });
    expect(response.status).toBe(413);
    expect(called).not.toHaveBeenCalled();
  });

  it("answers 413 without Content-Length and aborts the upstream request", async () => {
    const { over } = reading();
    const { body, source } = open(limit);
    const pending = send([...path], body);
    source.enqueue(new Uint8Array(1));
    const response = await pending;
    expect(response.status).toBe(413);
    expect(await response.json()).toMatchObject({ code: "request_too_large" });
    const seen = await over;
    expect(seen.complete).toBe(false);
    expect(seen.bytes).toBeLessThanOrEqual(limit);
  });

  it("forwards a whole body at the limit", async () => {
    const { over } = reading();
    const { body, source } = open(limit);
    source.close();
    expect((await send([...path], body)).status).toBe(201);
    expect(await over).toEqual({ bytes: limit, complete: true });
  });
});

describe("proxy streaming", () => {
  it("forwards a stalled upload before the body ends", async () => {
    const { first, over } = reading();
    const { body, source } = open(1_000);
    const pending = send(UPLOAD, body);
    await first; // the backend has bytes while the client is still sending
    source.close();
    expect((await pending).status).toBe(201);
    expect((await over).bytes).toBe(1_000);
  });

  it("passes on a refusal that arrives while the body is still open", async () => {
    backend = (_, response) => {
      response.writeHead(401, { "x-request-id": "rid-1" }).end("no");
    };
    const { body } = open(1_000);
    const response = await send(UPLOAD, body);
    expect(response.status).toBe(401);
    expect(response.headers.get("x-request-id")).toBe("rid-1");
    expect(await response.text()).toBe("no");
  });

  it("passes on a 401 to a complete body, with its cookies both ways", async () => {
    let cookie: string | undefined;
    backend = (request, response) => {
      cookie = request.headers.cookie;
      request.resume();
      request.on("end", () => {
        response.writeHead(401, { "set-cookie": ["a=1", "b=2"] }).end();
      });
    };
    const response = await send(["auth", "sign-in"], "{}", { cookie: "sid=1" });
    expect(response.status).toBe(401);
    expect(cookie).toBe("sid=1");
    expect(response.headers.getSetCookie()).toEqual(["a=1", "b=2"]);
  });

  it("aborts the upstream request when the client goes away", async () => {
    const { first, over } = reading();
    const { body, source } = open(1_000);
    const pending = send(UPLOAD, body);
    await first;
    source.error(new Error("client gone"));
    expect((await pending).status).toBe(502);
    expect((await over).complete).toBe(false);
  });

  /**
   * Every chunk handed to `fetch` is a framed socket write of its own; a million one-byte
   * chunks cost hundreds of MiB, so they must reach the backend merged.
   */
  it("merges very many tiny chunks before writing them upstream", async () => {
    let writes = 0;
    let bytes = 0;
    backend = (request, response) => {
      request.on("data", (chunk: Buffer) => {
        writes += 1;
        bytes += chunk.length;
      });
      request.on("end", () => response.writeHead(201).end());
    };
    let sent = 0;
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (sent === 12_500) return controller.close();
        controller.enqueue(new Uint8Array(16).fill(sent++ % 251));
      },
    });
    expect((await send(["cart"], body)).status).toBe(201);
    expect(bytes).toBe(200_000);
    expect(writes).toBeLessThan(200);
  });

  it("keeps the order and content across merged and large chunks", async () => {
    const received: Buffer[] = [];
    backend = (request, response) => {
      request.on("data", (chunk: Buffer) => received.push(chunk));
      request.on("end", () => response.writeHead(201).end());
    };
    const sizes = [1, 3, 70_000, 5, 65_536, 65_535, 2, 1];
    const parts = sizes.map((size, n) => new Uint8Array(size).fill(n + 1));
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        parts.forEach((part) => controller.enqueue(part));
        controller.close();
      },
    });
    expect((await send(["cart"], body)).status).toBe(201);
    expect(Buffer.concat(received).equals(Buffer.concat(parts))).toBe(true);
  });

  /** A body of `count` chunks of `size` bytes each, after an optional large first chunk. */
  function chunked(count: number, size: number, first = 0) {
    let left = count;
    return new ReadableStream<Uint8Array>({
      start(controller) {
        if (first) controller.enqueue(new Uint8Array(first));
      },
      pull(controller) {
        if (left-- === 0) return controller.close();
        controller.enqueue(new Uint8Array(size));
      },
    });
  }

  it("forwards a short body in tiny chunks whole", async () => {
    const { over } = reading();
    const count = FRAGMENT_RUN_CHUNKS - 1;
    expect((await send(["cart"], chunked(count, 1))).status).toBe(201);
    expect((await over).bytes).toBe(count);
  });

  it.each([
    ["from the start", 0],
    ["after a large first chunk", 500_000],
  ])("refuses very many tiny chunks %s and closes", async (_, first) => {
    reading();
    const response = await send(["cart"], chunked(20_000, 1, first));
    expect(response.status).toBe(400);
    expect(response.headers.get("connection")).toBe("close");
    expect(await response.json()).toMatchObject({ code: "request_fragmented" });
  });

  it("forwards a 10 MiB upload in ordinary chunks", async () => {
    const { over } = reading();
    const body = chunked(MAX_UPLOAD_BYTES / 1024, 1024);
    expect((await send(UPLOAD, body)).status).toBe(201);
    expect((await over).bytes).toBe(MAX_UPLOAD_BYTES);
  });
});
