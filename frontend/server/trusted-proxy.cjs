"use strict";
/**
 * Trusted-proxy boundary for the Next.js server process (SHOP-040, SECURITY T-19).
 * Preloaded with `node --require ./server/trusted-proxy.cjs server.js`. Before
 * Next.js sees any request, `x-forwarded-for` is rewritten to exactly one
 * address (the resolved client) and `forwarded` / `x-real-ip` are removed, so a
 * client reaching this server directly cannot choose the address the backend
 * rate-limits on. Next.js only fills the header when it is absent and a route
 * handler cannot see the socket, hence the hook at the HTTP server level.
 * The same hook refuses a request body anywhere but the API proxy: Next copies the
 * body of a page request before any application code runs (SECURITY section 9).
 * Not active under `next dev` (see docs/DEVELOPMENT.md).
 */
const http = require("node:http");
const {
  parseTrustedProxies,
  resolveClientAddress,
} = require("./client-address.cjs");

const INSTALLED = Symbol.for("eshop.trustedProxy.installed");

const API_PREFIX = "/api/v1/";

/** True for a request that carries a body to anything but the API proxy. */
function unwantedBody(request) {
  const { headers } = request;
  if (!headers["transfer-encoding"] && !Number(headers["content-length"] ?? 0))
    return false;
  try {
    // Dot segments are resolved first, as the router resolves them. Joined, not passed as a
    // base: "//page/api/v1/" would otherwise be read as a host name and an API path.
    const { pathname } = new URL(`http://host.invalid${request.url}`);
    return !pathname.startsWith(API_PREFIX);
  } catch {
    return true;
  }
}

/** 413 without reading the body; the connection is closed with it unread. */
function refuseBody(response) {
  response.writeHead(413, {
    "Content-Type": "application/problem+json",
    "Cache-Control": "no-store",
    Connection: "close",
  });
  response.end(
    JSON.stringify({
      type: "about:blank",
      title: "Content Too Large",
      status: 413,
      code: "request_too_large",
      detail: "The request body is too large.",
    }),
  );
}

/** The logs never hold the message, so the code says which setting stopped the start. */
function trustedProxies(value) {
  try {
    return parseTrustedProxies(value);
  } catch (error) {
    throw Object.assign(error, { code: "ERR_TRUSTED_PROXY_ADDRESSES" });
  }
}

function install() {
  if (http.Server.prototype[INSTALLED]) return;
  // Throws at startup on `*` or a malformed entry.
  const isTrusted = trustedProxies(process.env.TRUSTED_PROXY_ADDRESSES);
  const originalEmit = http.Server.prototype.emit;

  http.Server.prototype.emit = function emit(event, ...args) {
    // By default Node hides every header after the first 1,000 but still reads the body they
    // announce. No count limit: the size of all headers stays limited (16 KiB).
    if (event === "connection") this.maxHeadersCount = 0;
    // The application has no upgraded protocol, and Next copies the body of such a request too.
    if (event === "upgrade") {
      args[1].destroy();
      return true;
    }
    if (event === "request") {
      const request = args[0];
      if (unwantedBody(request)) {
        refuseBody(args[1]);
        return true;
      }
      const headers = request.headers;
      const client = resolveClientAddress(
        request.socket && request.socket.remoteAddress,
        headers["x-forwarded-for"],
        isTrusted,
      );
      delete headers["x-forwarded-for"];
      delete headers["forwarded"];
      delete headers["x-real-ip"];
      if (client !== null) headers["x-forwarded-for"] = client;
    }
    return originalEmit.call(this, event, ...args);
  };
  Object.defineProperty(http.Server.prototype, INSTALLED, { value: true });
}

install();
