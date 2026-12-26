"use strict";
/**
 * JSON logs for the Next.js server process (NFR-OBS-001, SECURITY section 14). Preloaded
 * first with `node --require ./server/json-logs.cjs`. Next.js and React write free text to
 * the console, including request URLs with their query and error messages, so nothing they
 * pass is written as it is: errors become type, frames, code and digest; the few known
 * startup lines are kept; all other text is withheld. It also gives every request a checked
 * `X-Request-ID`, which the log lines written while serving it carry.
 * Not active under `next dev`.
 */
const { AsyncLocalStorage } = require("node:async_hooks");
const http = require("node:http");
const { format, stripVTControlCharacters } = require("node:util");
const { formatLine, errorFields, writeLine } = require("./log-format.cjs");
const {
  REQUEST_ID_HEADER,
  CURRENT_REQUEST_ID,
  resolveRequestId,
} = require("./request-id.cjs");

const LEVELS = {
  debug: "DEBUG",
  trace: "DEBUG",
  log: "INFO",
  info: "INFO",
  warn: "WARNING",
  error: "ERROR",
  // These write to stdout on their own, not through the methods above.
  dir: "INFO",
  dirxml: "INFO",
  table: "INFO",
  group: "INFO",
  groupCollapsed: "INFO",
  count: "INFO",
  countReset: "WARNING",
  timeLog: "INFO",
  timeEnd: "INFO",
};
/** How long a process that has to exit waits for a slow reader to take its last record. */
const FLUSH_TIMEOUT_MS = 2000;
/** The startup lines of Next.js: fixed words, a version, a duration and the listen address. */
const STARTUP =
  /^(?:▲ Next\.js [\w.-]+(?: \([\w ]+\))?|✓ Starting\.\.\.|✓ (?:Ready in|Running next\.config took) [\d.]+ ?m?s|- (?:Local|Network): +http:\/\/[\w.[\]:-]+)$/;

const requests = new AsyncLocalStorage();

function record(level, logger, event, extra) {
  return formatLine({
    level,
    logger,
    event,
    extra,
    correlationId: requests.getStore() ?? null,
  });
}

function consoleLine(method, args) {
  try {
    const error = args.find((value) => typeof value?.stack === "string");
    if (error) {
      return record(
        LEVELS[method],
        "next.server",
        "server error",
        errorFields(error),
      );
    }
    const text = stripVTControlCharacters(format(...args)).trim();
    if (!text) return "";
    const event = STARTUP.test(text) ? text : "console output withheld";
    return record(LEVELS[method], "next.console", event);
  } catch {
    // Reading a hostile argument may throw; the caller of console must not.
    return record(LEVELS[method], "next.console", "console output withheld");
  }
}

function installConsole() {
  for (const method of Object.keys(LEVELS)) {
    console[method] = (...args) => writeLine(consoleLine(method, args));
  }
}

/** Exits once the queued records are written, or after a bounded wait. */
function exitAfter(line) {
  const exit = () => process.exit(1);
  process.exitCode = 1;
  setTimeout(exit, FLUSH_TIMEOUT_MS);
  writeLine(line, exit);
}

/** Node would print warnings and fatal errors itself, message and values included. */
function installProcessHandlers() {
  process.removeAllListeners("warning");
  process.on("warning", (warning) => {
    const { exc_type, code } = errorFields(warning);
    writeLine(record("WARNING", "node", "process warning", { exc_type, code }));
  });
  process.on("uncaughtException", (error) => {
    const line = record(
      "ERROR",
      "node",
      "uncaught exception",
      errorFields(error),
    );
    // Next.js adds its own handlers and keeps serving; before that, fail as Node would.
    if (process.listenerCount("uncaughtException") === 1) exitAfter(line);
    else writeLine(line);
  });
}

function installRequestIds() {
  const originalEmit = http.Server.prototype.emit;
  globalThis[CURRENT_REQUEST_ID] = () => requests.getStore() ?? null;
  http.Server.prototype.emit = function emit(event, ...args) {
    if (event !== "request") return originalEmit.call(this, event, ...args);
    const { headers } = args[0];
    const id = resolveRequestId(headers[REQUEST_ID_HEADER]);
    headers[REQUEST_ID_HEADER] = id;
    return requests.run(id, () => originalEmit.call(this, event, ...args));
  };
}

installConsole();
installProcessHandlers();
installRequestIds();
