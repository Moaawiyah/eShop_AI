"use strict";
/**
 * One log line of the frontend server (NFR-OBS-001): JSON with the field names of
 * `backend/app/core/logging.py`. Like the backend it never writes exception messages,
 * only the type and the stack frames.
 */
const SERVICE = "eshop-frontend";

// `at name (location:line:column)`; anything else in a stack may be message text.
// Paths may hold parentheses (route groups such as `(storefront)`), never a query.
const FRAME =
  /^\s+at (?:async )?(?:[\w$.<>[\] ]{1,120} \()?(?:file:\/\/|node:|\/)[^?#]*:\d+:\d+\)?$/;
const TYPE_NAME = /^[A-Za-z_$][\w$.]{0,63}$/;
// `ECONNREFUSED`, or the lower-case problem codes of the API client (`network_error`).
const ERROR_CODE = /^(?:[A-Z][A-Z0-9_]{1,63}|[a-z]+(?:_[a-z]+){1,6})$/;
const DIGEST = /^[\w-]{1,64}$/;

function formatLine({
  level,
  logger,
  event,
  correlationId = null,
  extra = {},
}) {
  return (
    JSON.stringify({
      timestamp: new Date().toISOString(),
      level,
      service: SERVICE,
      logger,
      event,
      correlation_id: correlationId,
      ...extra,
    }) + "\n"
  );
}

const matching = (value, pattern) =>
  typeof value === "string" && pattern.test(value) ? value : undefined;

/**
 * The stack without its `Name: message` header, or null when the header cannot be told
 * apart from the frames: a message changed after the stack was captured leaves the old
 * one there, and its lines may look like frames.
 */
function afterHeader(stack, message) {
  if (!message) {
    const first = stack.split("\n", 1)[0];
    return /^[\w$]*( \[\w+\])?:? *$/.test(first)
      ? stack.slice(first.length)
      : null;
  }
  const start = stack.indexOf(message);
  if (start < 0 || stack.slice(0, start).includes("\n")) return null;
  const rest = stack.slice(start + message.length);
  return rest === "" || rest.startsWith("\n") ? rest : null;
}

function safeFields(error) {
  if (typeof error?.stack !== "string") {
    return { exc_type: matching(error?.name, TYPE_NAME) ?? typeof error };
  }
  const frames = afterHeader(error.stack, String(error.message ?? ""));
  return {
    exc_type: matching(error.name, TYPE_NAME) ?? "Error",
    exc_frames: frames
      ?.split("\n")
      .filter((line) => FRAME.test(line))
      .slice(0, 30)
      .map((line) => line.trim().slice(3)),
    code:
      matching(error.code, ERROR_CODE) ??
      matching(error.cause?.code, ERROR_CODE),
    digest: matching(error.digest, DIGEST),
  };
}

/** The safe parts of a thrown value; `JSON.stringify` leaves out the undefined ones. */
function errorFields(error) {
  try {
    return safeFields(error);
  } catch {
    // A getter that throws, or a message that cannot be turned into text.
    return { exc_type: "unreadable" };
  }
}

/** A reader that went away is not a reason to stop: the record is dropped. */
const ignore = () => {};

/**
 * Writes to stdout without ever throwing. A pipe is asynchronous on Linux: the stream
 * queues what does not fit, in order. `done` runs once the record is written or lost.
 */
function writeLine(line, done) {
  try {
    const { stdout } = process;
    if (!stdout.listeners?.("error").includes(ignore))
      stdout.on?.("error", ignore);
    stdout.write(line, done);
  } catch {
    done?.();
  }
}

module.exports = { formatLine, errorFields, writeLine };
