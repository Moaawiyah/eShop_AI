"use strict";
/**
 * Ends kept-alive connections before the process stops (SHOP-086), as the backend does
 * (`backend/app/api/draining.py`). At SIGTERM Next.js closes every idle connection, and a request
 * that a visitor's side sends on one of them in that moment is lost. So the orchestrator creates a
 * file a few seconds earlier: while it exists every answer carries `Connection: close`, Node ends
 * the connection after it (a stream after its end), and none is left idle when the signal comes.
 * Preloaded with `node --require ./server/drain.cjs`, because every answer passes the HTTP server:
 * pages, static files, the API proxy and errors. Not active under `next dev`.
 */
const { rmSync } = require("node:fs");
const { access } = require("node:fs/promises");
const http = require("node:http");
const { isMainThread } = require("node:worker_threads");
const { errorFields, formatLine, writeLine } = require("./log-format.cjs");

/** At most four looks a second, however many requests there are. */
const CHECK_MS = 250;
const LOGGER = "frontend.server";
const drainFile = process.env.DRAIN_FILE || "/tmp/draining";
let draining = false;

/** `/tmp` outlives a restart of the container within its pod, and so would the file. */
function forgetOldFile() {
  try {
    rmSync(drainFile, { force: true });
  } catch (error) {
    const { code } = errorFields(error);
    const event = "old drain file not removed";
    writeLine(
      formatLine({ level: "WARNING", logger: LOGGER, event, extra: { code } }),
    );
  }
}

async function look() {
  const before = draining;
  draining = await access(drainFile).then(
    () => true,
    () => false,
  );
  if (draining && !before) {
    const event = "draining: each connection ends after its answer";
    writeLine(formatLine({ level: "INFO", logger: LOGGER, event }));
  }
  setTimeout(look, CHECK_MS).unref();
}

/** Decided when the headers are written: a request may have arrived before the drain began. */
function endConnectionWhenDraining(response) {
  const { writeHead } = response;
  response.writeHead = function drainingWriteHead(...args) {
    if (draining && !this.headersSent) this.setHeader("Connection", "close");
    return writeHead.apply(this, args);
  };
}

function install() {
  const originalEmit = http.Server.prototype.emit;
  http.Server.prototype.emit = function emit(event, ...args) {
    if (event === "request") endConnectionWhenDraining(args[1]);
    return originalEmit.call(this, event, ...args);
  };
  forgetOldFile();
  look();
}

// A worker thread loads the preloads as well and must not remove the file.
if (isMainThread) install();
