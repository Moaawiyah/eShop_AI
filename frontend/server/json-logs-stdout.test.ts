// @vitest-environment node
/** Logging must never throw or stop the server, whatever happens to stdout. */
import { spawn } from "node:child_process";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const here = fileURLToPath(new URL(".", import.meta.url));
const PRELOAD = ["--require", join(here, "json-logs.cjs")];

type Reader = "closed" | "slow";

/** A real child: its stdout is closed at once, or read only after it has filled the pipe. */
function run(script: string, reader: Reader, args = PRELOAD) {
  const child = spawn(process.execPath, [...args, "-e", script], {
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stdout = "";
  let stderr = "";
  child.stderr.on("data", (chunk) => (stderr += String(chunk)));
  if (reader === "closed") child.stdout.destroy();
  else
    setTimeout(
      () => child.stdout.on("data", (chunk) => (stdout += String(chunk))),
      700,
    );
  return new Promise<{ status: number | null; stderr: string; out: string[] }>(
    (done) =>
      child.on("close", (status) =>
        done({ status, stderr, out: stdout.split("\n").filter(Boolean) }),
      ),
  );
}

const SERVE = `
  const http = require("node:http");
  const server = http.createServer((req, res) => {
    console.error(new Error("x"));
    res.end("ok");
  });
  server.listen(0, "127.0.0.1", async () => {
    const url = "http://127.0.0.1:" + server.address().port;
    for (let i = 0; i < 5; i++) {
      process.stderr.write((await fetch(url)).status + " ");
      await new Promise((done) => setTimeout(done, 30));
    }
    server.close();
  });
`;
const FLOOD = `for (let i = 0; i < 2000; i++) console.error("x");`;
/** Stands for the handler Next.js adds: with it the process must keep running. */
const SURVIVE = `
  process.on("uncaughtException", () => {});
  setTimeout(() => process.stderr.write("alive"), 100);
`;

describe("a closed stdout", () => {
  it("does not stop a server that logs on every request", async () => {
    const { status, stderr } = await run(SERVE, "closed");
    expect(stderr).toBe("200 200 200 200 200 ");
    expect(status).toBe(0);
  });

  it("still exits with 1 after a fatal error", async () => {
    const script = `setTimeout(() => { throw new Error("boom"); }, 100);`;
    expect((await run(script, "closed")).status).toBe(1);
  });

  it("does not stop the proxy's logger without the preload", async () => {
    const format = JSON.stringify(join(here, "log-format.cjs"));
    const script = `
      const { writeLine } = require(${format});
      writeLine("a\\n");
      setTimeout(() => { writeLine("b\\n"); process.stderr.write("alive"); }, 100);
    `;
    const { status, stderr } = await run(script, "closed", []);
    expect({ status, stderr }).toEqual({ status: 0, stderr: "alive" });
  });
});

describe("a full stdout pipe with a slow reader", () => {
  it("writes every record, the fatal one last and complete, then exits", async () => {
    const script = `${FLOOD} setTimeout(() => { throw new Error("boom"); }, 0);`;
    const { status, stderr, out } = await run(script, "slow");
    expect({ status, stderr }).toEqual({ status: 1, stderr: "" });
    const events = out.map(
      (line) => (JSON.parse(line) as { event: string }).event,
    );
    expect(events).toHaveLength(2001);
    expect(events.at(-1)).toBe("uncaught exception");
  });

  it("keeps running when another handler keeps the process alive", async () => {
    const script = `${FLOOD} ${SURVIVE} setTimeout(() => { throw new Error("y"); }, 0);`;
    const { status, stderr, out } = await run(script, "slow");
    expect({ status, stderr }).toEqual({ status: 0, stderr: "alive" });
    expect(out).toHaveLength(2001);
  });

  it("gives up after a bounded wait when nobody reads", async () => {
    const child = spawn(
      process.execPath,
      [...PRELOAD, "-e", `${FLOOD} throw new Error("boom");`],
      { stdio: ["ignore", "pipe", "ignore"] },
    );
    const started = Date.now();
    const status = await new Promise((done) => child.on("exit", done));
    expect(status).toBe(1);
    expect(Date.now() - started).toBeLessThan(4500);
  });
});
