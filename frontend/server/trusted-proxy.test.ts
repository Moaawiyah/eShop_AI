// @vitest-environment node
import { spawn, type ChildProcess } from "node:child_process";
import { request } from "node:http";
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
