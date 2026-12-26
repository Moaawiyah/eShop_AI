// @vitest-environment node
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const here = fileURLToPath(new URL(".", import.meta.url));

/** Runs a script in a real Node process with the preload, as the container does. */
function run(script: string, env: Record<string, string> = {}) {
  const result = spawnSync(
    process.execPath,
    [
      "--require",
      join(here, "json-logs.cjs"),
      "--require",
      join(here, "trusted-proxy.cjs"),
      "-e",
      script,
    ],
    { encoding: "utf-8", env: { ...process.env, ...env } },
  );
  const output = result.stdout + result.stderr;
  const lines = output
    .split("\n")
    .filter(Boolean)
    .map((line) => JSON.parse(line) as Record<string, unknown>);
  return { status: result.status, output, lines };
}

const PRIVATE =
  /jane@example\.com|hunter2|my search|Main Street|eshop_session|\?q=/;

const NOISY = `
  console.log("▲ Next.js 16.4.6");
  console.log("✓ Ready in %s", "12ms");
  console.log("- Local:         http://localhost:3000");
  console.log("✓ Running next.config took %s", "0.5ms");
  console.error("Failed to handle request for /search?q=my search");
  console.warn("address: 1 Main Street", { cookie: "eshop_session=x" });
  const error = new TypeError("no user jane@example.com\\n    at hunter2 (/x.js:1:1)");
  error.digest = "123456";
  console.error("⨯", error);
  console.info({ password: "hunter2" });
  console.debug("jane@example.com");
  process.emitWarning("jane@example.com", "DeprecationWarning", "DEP0001");
`;

describe("JSON logs of the frontend server", () => {
  it("writes one JSON object per line with the backend's field names", () => {
    const { lines } = run(NOISY);
    for (const line of lines) {
      expect(line).toMatchObject({ service: "eshop-frontend" });
      expect(Object.keys(line).slice(0, 6)).toEqual([
        "timestamp",
        "level",
        "service",
        "logger",
        "event",
        "correlation_id",
      ]);
      expect(line.timestamp).toMatch(/^\d{4}-\d\d-\d\dT[\d:]{8}\.\d{3}Z$/);
    }
    const events = lines.map((line) => line.event);
    expect(events).toContain("▲ Next.js 16.4.6");
    expect(events).toContain("✓ Ready in 12ms");
    expect(events).toContain("✓ Running next.config took 0.5ms");
    expect(events).toContain("- Local:         http://localhost:3000");
  });

  it("drops free text and error messages, keeping type, frames and digest", () => {
    const { output, lines } = run(NOISY);
    expect(output).not.toMatch(PRIVATE);
    const failure = lines.find((line) => line.event === "server error");
    expect(failure).toMatchObject({
      level: "ERROR",
      exc_type: "TypeError",
      digest: "123456",
    });
    expect((failure?.exc_frames as string[]).length).toBeGreaterThan(0);
    expect(
      lines.filter((line) => line.event === "console output withheld").length,
    ).toBeGreaterThanOrEqual(4);
    expect(lines).toContainEqual(
      expect.objectContaining({ event: "process warning", code: "DEP0001" }),
    );
  });

  it("covers every console method and survives hostile arguments", () => {
    const { status, output, lines } = run(`
      const secret = "jane@example.com";
      for (const method of ["dir", "dirxml", "table", "trace", "group", "groupCollapsed", "count", "countReset"])
        console[method](secret);
      console.dir({ secret }, { depth: 1 });
      console.time(secret); console.timeLog(secret); console.timeEnd(secret);
      console.assert(false, secret);
      console.error({ get stack() { throw new Error(secret); } });
      console.error({ stack: "s", message: Object.create(null) });
      console.log("%s", { toString() { throw new Error(secret); } });
      console.log("✓ Ready in 1ms");
    `);
    expect(status).toBe(0);
    expect(output).not.toMatch(PRIVATE);
    expect(lines.at(-1)).toMatchObject({ event: "✓ Ready in 1ms" });
  });

  it("logs an uncaught exception as JSON and exits", () => {
    const { status, output, lines } = run(
      `setTimeout(() => { throw new Error("jane@example.com"); });`,
    );
    expect(status).toBe(1);
    expect(output).not.toMatch(PRIVATE);
    expect(lines.at(-1)).toMatchObject({
      level: "ERROR",
      event: "uncaught exception",
    });
  });

  it("logs a bad trusted-proxy setting at startup without the value", () => {
    // The application must not start behind a preload that failed.
    const { status, output, lines } = run(`console.log("✓ Ready in 9ms");`, {
      TRUSTED_PROXY_ADDRESSES: "hunter2",
    });
    expect(output).not.toContain("Ready in 9ms");
    expect(status).toBe(1);
    expect(output).not.toMatch(PRIVATE);
    expect(lines.at(-1)).toMatchObject({
      code: "ERR_TRUSTED_PROXY_ADDRESSES",
    });
  });

  it("gives each request a checked ID that its log lines carry", () => {
    const { lines } = run(`
      const http = require("node:http");
      const server = http.createServer(async (req, res) => {
        await new Promise((done) => setTimeout(done, 5));
        console.error(new Error("x"));
        res.end(req.headers["x-request-id"]);
      });
      server.listen(0, "127.0.0.1", async () => {
        const url = "http://127.0.0.1:" + server.address().port;
        const get = async (id) =>
          (await fetch(url, { headers: { "x-request-id": id } })).text();
        const ids = await Promise.all([get("good-request-id"), get("bad id")]);
        console.log("✓ Ready in 1ms");
        process.stdout.write(JSON.stringify({ ids }) + "\\n");
        server.close();
      });
    `);
    const ids = lines.find((line) => line.ids)?.ids as string[];
    expect(ids[0]).toBe("good-request-id");
    expect(ids[1]).toMatch(/^[0-9a-f]{32}$/);
    expect(
      lines
        .filter((line) => line.event === "server error")
        .map((line) => line.correlation_id)
        .sort(),
    ).toEqual([...ids].sort());
    expect(
      lines.find((line) => line.event === "✓ Ready in 1ms")?.correlation_id,
    ).toBeNull();
  });

  it("passes the repository's log leak scan", () => {
    const directory = mkdtempSync(join(tmpdir(), "eshop-logs-"));
    try {
      const logs = join(directory, "logs");
      mkdirSync(logs);
      writeFileSync(join(logs, "frontend.log"), run(NOISY).output);
      writeFileSync(
        join(directory, "secrets"),
        "jane@example.com\nhunter2-password\n",
      );
      const scan = spawnSync(
        "python3",
        [
          join(here, "../../scripts/log_leak_scan.py"),
          "--secrets-file",
          join(directory, "secrets"),
          "--expect",
          "frontend.log",
          logs,
        ],
        { encoding: "utf-8" },
      );
      expect(scan.stdout).toContain("0 findings");
      expect(scan.status).toBe(0);
    } finally {
      rmSync(directory, { recursive: true, force: true });
    }
  });
});
