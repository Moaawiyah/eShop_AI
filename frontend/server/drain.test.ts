// @vitest-environment node
import { spawn, type ChildProcess } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { Agent, request, type IncomingMessage } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

const PRELOAD = fileURLToPath(new URL("./drain.cjs", import.meta.url));
/** Answers in the ways Next.js does; `/later` and `/stream` end when `/go` is requested. */
const SERVER = `
const http = require("node:http");
let waiting = [];
http.createServer((req, res) => {
  const { url } = req;
  req.resume();
  if (url === "/head") return res.writeHead(500, { "content-type": "text/plain" }).end("x");
  if (url === "/later") return waiting.push(() => res.end("late"));
  if (url === "/stream") { res.write("a"); return waiting.push(() => res.end("b")); }
  res.end("ok");
  if (url === "/go") waiting.splice(0).forEach((end) => end());
}).listen(0, "127.0.0.1", function () { console.log("PORT=" + this.address().port); });
`;

let folder: string;
let file: string;
let child: ChildProcess;
let output: string;
let port: number;
let agent: Agent;

async function until(condition: () => boolean | Promise<boolean>) {
  while (!(await condition()))
    await new Promise((done) => setTimeout(done, 20));
}

async function start() {
  output = "";
  child = spawn(process.execPath, ["--require", PRELOAD, "-e", SERVER], {
    env: { ...process.env, DRAIN_FILE: file },
  });
  child.stdout?.on("data", (chunk) => (output += String(chunk)));
  await until(() => output.includes("PORT="));
  port = Number(/PORT=(\d+)/.exec(output)?.[1]);
}

beforeEach(() => {
  folder = mkdtempSync(join(tmpdir(), "drain-"));
  file = join(folder, "draining");
  agent = new Agent({ keepAlive: true });
});

afterEach(() => {
  child.kill();
  agent.destroy();
  rmSync(folder, { recursive: true });
});

/** Resolves with the headers; the body follows in `text`. */
function open(path: string, method = "GET") {
  return new Promise<IncomingMessage>((resolve, reject) => {
    const sent = request({ port, host: "127.0.0.1", path, method, agent });
    sent.on("response", resolve).on("error", reject);
    sent.end(method === "POST" ? "body" : undefined);
  });
}

async function text(response: IncomingMessage) {
  let body = "";
  for await (const chunk of response) body += String(chunk);
  return body;
}

async function ask(path: string, method?: string) {
  const response = await open(path, method);
  return {
    connection: response.headers.connection,
    body: await text(response),
  };
}

const logs = () =>
  output
    .split("\n")
    .filter((line) => line.startsWith("{"))
    .map((line) => JSON.parse(line) as Record<string, unknown>);

async function drain() {
  writeFileSync(file, "");
  await until(async () => (await ask("/")).connection === "close");
}

describe("while the drain file exists", () => {
  it("every answer ends its connection, until the file is gone", async () => {
    await start();
    expect(await ask("/")).toEqual({ connection: "keep-alive", body: "ok" });
    await drain();
    for (const [path, method, body] of [
      ["/", "GET", "ok"],
      ["/", "POST", "ok"],
      ["/head", "GET", "x"],
    ] as const) {
      expect(await ask(path, method)).toEqual({ connection: "close", body });
    }
    expect(logs()).toEqual([
      expect.objectContaining({
        level: "INFO",
        service: "eshop-frontend",
        logger: "frontend.server",
        event: "draining: each connection ends after its answer",
      }),
    ]);
    rmSync(file);
    await until(async () => (await ask("/")).connection === "keep-alive");
  });

  it("a request that arrived before is answered with the end as well", async () => {
    await start();
    const late = ask("/later");
    await drain();
    await ask("/go");
    expect(await late).toEqual({ connection: "close", body: "late" });
  });

  it("streams are not cut", async () => {
    await start();
    const before = await open("/stream");
    await drain();
    const during = await open("/stream");
    expect(before.headers.connection).toBe("keep-alive");
    expect(during.headers.connection).toBe("close");
    await ask("/go");
    expect(await Promise.all([text(before), text(during)])).toEqual([
      "ab",
      "ab",
    ]);
  });
});

describe("at start", () => {
  it("an old file is removed", async () => {
    writeFileSync(file, "");
    await start();
    expect(existsSync(file)).toBe(false);
    expect((await ask("/")).connection).toBe("keep-alive");
    expect(logs()).toEqual([]);
  });

  it("says so when it cannot be removed", async () => {
    mkdirSync(file); // not a file: refused, as on a read-only file system
    await start();
    expect(logs()[0]).toMatchObject({
      level: "WARNING",
      event: "old drain file not removed",
      code: "ERR_FS_EISDIR",
    });
  });
});
