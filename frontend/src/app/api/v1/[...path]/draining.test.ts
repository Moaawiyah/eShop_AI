// @vitest-environment node
import { createServer, type AddressInfo, type Server } from "node:net";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createServerApi } from "@/lib/api/server-client";

import { GET, POST } from "./route";

/**
 * A backend that announces the end of the connection but leaves it open, so only the caller can
 * be the one that stops using it. Node's own HTTP server would close it.
 */
let server: Server;
let connection: string;
/** The number of the connection each request arrived on. */
let arrivals: number[];

beforeEach(async () => {
  let connections = 0;
  arrivals = [];
  connection = "close";
  server = createServer((socket) => {
    const number = (connections += 1);
    socket.on("error", () => undefined);
    socket.on("data", () => {
      arrivals.push(number);
      socket.write(
        `HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 12\r\nconnection: ${connection}\r\n\r\n{"items":[]}`,
      );
    });
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const { port } = server.address() as AddressInfo;
  vi.stubEnv("BACKEND_INTERNAL_URL", `http://127.0.0.1:${port}`);
});

afterEach(() => {
  vi.unstubAllEnvs();
  server.close();
});

const proxied = (handler: typeof GET, method: string) => async () => {
  const response = await handler(
    new Request("http://web/api/v1/x", { method }),
    { params: Promise.resolve({ path: ["x"] }) },
  );
  expect(response.status).toBe(200);
  expect(response.headers.has("connection")).toBe(false);
  await response.text();
};
const reads = [
  ["proxy GET", proxied(GET, "GET")],
  ["proxy POST", proxied(POST, "POST")],
  ["page read", () => createServerApi().get("/api/v1/categories")],
] as const;

async function threeTimes(send: () => Promise<unknown>) {
  for (let turn = 0; turn < 3; turn += 1) {
    await send();
    await new Promise((done) => setTimeout(done, 20));
  }
}

describe("a backend that is draining sends `Connection: close`", () => {
  it.each(reads)("%s: the next one uses a new connection", async (_, send) => {
    await threeTimes(send);
    expect(arrivals).toEqual([1, 2, 3]);
  });

  it.each(reads)("%s: is kept alive otherwise", async (_, send) => {
    connection = "keep-alive";
    await threeTimes(send);
    expect(arrivals).toEqual([1, 1, 1]);
  });

  it("a kept-alive connection is given up once the backend starts draining", async () => {
    const [, get] = reads[0];
    const [, post] = reads[1];
    connection = "keep-alive";
    await threeTimes(get);
    connection = "close";
    await threeTimes(post);
    expect(arrivals).toEqual([1, 1, 1, 1, 2, 3]);
  });
});
