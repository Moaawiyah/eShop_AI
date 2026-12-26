"use strict";
/**
 * One log line of the frontend server (NFR-OBS-001): JSON with the field names of
 * `backend/app/core/logging.py`. Like the backend it never writes exception messages,
 * only the type and the stack frames.
 */
const SERVICE = "eshop-frontend";

// `at name (location:line:column)`; anything else in a stack may be message text.
const FRAME =
  /^\s+at (?:[\w$.<>[\] ]{1,120} \()?(?:file:\/\/|node:|\/)[^()?#]*:\d+:\d+\)?$/;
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

/** The safe parts of a thrown value; `JSON.stringify` leaves out the undefined ones. */
function errorFields(error) {
  if (typeof error?.stack !== "string") {
    return { exc_type: matching(error?.name, TYPE_NAME) ?? typeof error };
  }
  // The message is cut out first: it could contain lines that look like frames.
  const message = String(error.message ?? "");
  const stack = message ? error.stack.split(message).join("") : error.stack;
  return {
    exc_type: matching(error.name, TYPE_NAME) ?? "Error",
    exc_frames: stack
      .split("\n")
      .filter((line) => FRAME.test(line))
      .slice(0, 30)
      .map((line) => line.trim().slice(3)),
    code:
      matching(error.code, ERROR_CODE) ??
      matching(error.cause?.code, ERROR_CODE),
    digest: matching(error.digest, DIGEST),
  };
}

module.exports = { formatLine, errorFields };
