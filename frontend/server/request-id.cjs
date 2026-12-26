"use strict";
/**
 * The correlation ID of a request (`X-Request-ID`), with the backend's rule
 * (`backend/app/api/middleware.py`): a well-formed incoming value is kept, anything
 * else is replaced, so no caller can put free text into the logs.
 */
const { randomUUID } = require("node:crypto");

const REQUEST_ID_HEADER = "x-request-id";
/** Where the server preload publishes "the ID of the current request" to application code. */
const CURRENT_REQUEST_ID = Symbol.for("eshop.requestId");
const VALID_REQUEST_ID = /^[A-Za-z0-9._-]{8,64}$/;

function resolveRequestId(value) {
  if (typeof value === "string" && VALID_REQUEST_ID.test(value)) return value;
  return randomUUID().replaceAll("-", "");
}

/** The current request's ID, or null outside a request and without the preload. */
function currentRequestId() {
  return globalThis[CURRENT_REQUEST_ID]?.() ?? null;
}

module.exports = {
  REQUEST_ID_HEADER,
  CURRENT_REQUEST_ID,
  resolveRequestId,
  currentRequestId,
};
