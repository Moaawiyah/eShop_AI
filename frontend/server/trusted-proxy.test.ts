// @vitest-environment node
import { spawn, type ChildProcess } from "node:child_process";
import { request } from "node:http";
import { connect } from "node:net";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it } from "vitest";

const PRELOAD = fileURLToPath(new URL("./trusted-proxy.cjs", import.meta.url));
// Echoes what a route handler would receive.
const ECHO = `
const http = require("node:http");
http.createServer((req, res) => {
  res.setHeader("content-type", "application/json");
  res.end(JSON.stringify({
    xff: req.headers["x-forwarded-for"] ?? null,
    forwarded: req.headers["forwarded"] ?? null,
    realIp: req.headers["x-real-ip"] ?? null,
  }));
}).on("upgrade", (req, socket) => {
  socket.end("HTTP/1.1 101 reached the application\\r\\n\\r\\n");
}).listen(0, "127.0.0.1", function () { console.log("PORT=" + this.address().port); });
`;

type Echo = {
  xff: string | null;
  forwarded: string | null;
  realIp: string | null;
};
const children: ChildProcess[] = [];

afterEach(() => {
  for (const child of children.splice(0)) child.kill();
});

function start(trusted: string | undefined): Promise<number> {
  const env = { ...process.env };
  delete env.TRUSTED_PROXY_ADDRESSES;
  if (trusted !== undefined) env.TRUSTED_PROXY_ADDRESSES = trusted;
  const child = spawn(process.execPath, ["--require", PRELOAD, "-e", ECHO], {
    env,
  });
  children.push(child);
  return new Promise((resolve, reject) => {
    child.stdout.on("data", (chunk: Buffer) => {
      const match = /PORT=(\d+)/.exec(String(chunk));
      if (match) resolve(Number(match[1]));
    });
    child.on("exit", (code) =>
      reject(new Error(`server exited early: ${code}`)),
    );
  });
}

function get(port: number, headers: Record<string, string>): Promise<Echo> {
  return new Promise((resolve, reject) => {
    const req = request({ host: "127.0.0.1", port, headers }, (res) => {
      let body = "";
      res.on("data", (c: Buffer) => (body += c));
      res.on("end", () => resolve(JSON.parse(body) as Echo));
    });
    req.on("error", reject);
    req.end();
  });
}

describe("trusted-proxy preload", () => {
  it("replaces a spoofed header with the socket address and drops the others", async () => {
    const port = await start(undefined);
    const echo = await get(port, {
      "x-forwarded-for": "203.0.113.1",
      forwarded: "for=203.0.113.1",
      "x-real-ip": "203.0.113.1",
    });
    expect(echo).toEqual({ xff: "127.0.0.1", forwarded: null, realIp: null });
  });

  it("honours the header from a trusted proxy and keeps one address", async () => {
    const port = await start("127.0.0.1");
    const echo = await get(port, {
      "x-forwarded-for": "203.0.113.1, 198.51.100.7",
    });
    expect(echo.xff).toBe("198.51.100.7");
  });

  it("refuses to start with a wildcard", async () => {
    await expect(start("*")).rejects.toThrow(/exited early/);
  });
});

/** The status, and whether the application behind the preload saw the request. */
function send(
  port: number,
  path: string,
  headers: Record<string, string>,
): Promise<{ status: number; reachedApp: boolean }> {
  return new Promise((resolve, reject) => {
    const req = request(
      { host: "127.0.0.1", port, path, method: "POST", headers },
      (res) => {
        let body = "";
        res.on("data", (c: Buffer) => (body += c));
        res.on("end", () =>
          resolve({
            status: res.statusCode ?? 0,
            reachedApp: body.includes('"xff"'),
          }),
        );
      },
    );
    req.on("error", reject);
    // The body is never finished: the answer must not wait for it.
    if (headers["content-length"] === "0") req.end();
    else req.write("a");
  });
}

/** Everything the server answers to these exact bytes until it closes the connection. */
function raw(port: number, bytes: string): Promise<string> {
  return new Promise((resolve) => {
    let answer = "";
    const socket = connect(port, "127.0.0.1", () => socket.write(bytes));
    socket.setTimeout(3000, () => socket.destroy());
    socket.on("data", (chunk) => (answer += chunk.toString()));
    socket.on("error", () => undefined); // a reset is an answer too
    socket.on("close", () => resolve(answer));
  });
}

/**
 * Next copies the body of a page request before any of the application's code runs, and
 * one-byte chunks make that copy cost hundreds of bytes per byte. No page takes a body.
 */
describe("request bodies outside the API", () => {
  const chunked = { "transfer-encoding": "chunked" };

  it.each([
    "/",
    "/c/audio",
    "//api/v1/x",
    "//page/api/v1/x", // not a host name followed by an API path
    "/\\page/api/v1/x",
    "http://page/api/v1/x",
    "/api/v1/../../c",
    "/api/v1/%2e%2e/%2e%2e/c",
    "/api/other",
  ])("are refused before the application sees them: %s", async (path) => {
    const port = await start(undefined);
    for (const headers of [chunked, { "content-length": "900000" }]) {
      expect(await send(port, path, headers)).toEqual({
        status: 413,
        reachedApp: false,
      });
    }
  });

  it("are refused when filler headers push the body's own header out of view", async () => {
    // Node shows the first 1,000 headers by default but reads the body by all of them.
    const port = await start(undefined);
    const filler = "a:\r\n".repeat(1100);
    for (const framing of [
      "Content-Length: 900000",
      "Transfer-Encoding: chunked",
    ]) {
      const answer = await raw(
        port,
        `POST / HTTP/1.1\r\nHost: x\r\n${filler}${framing}\r\n\r\n1\r\na`,
      );
      expect(answer).toMatch(/^HTTP\/1\.1 413 /);
      expect(answer).not.toContain('"xff"');
    }
  });

  it("cannot arrive as a protocol upgrade: the application has none", async () => {
    const port = await start(undefined);
    const answer = await raw(
      port,
      "POST / HTTP/1.1\r\nHost: x\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n" +
        "Transfer-Encoding: chunked\r\n\r\n1\r\na",
    );
    expect(answer).toBe("");
  });

  it("leaves bodiless requests to pages alone", async () => {
    const port = await start(undefined);
    expect(await send(port, "/", { "content-length": "0" })).toEqual({
      status: 200,
      reachedApp: true,
    });
  });
});
