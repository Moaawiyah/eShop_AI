"use strict";
/**
 * Trusted-proxy boundary for the Next.js server process (SHOP-040, SECURITY T-19).
 * Preloaded with `node --require ./server/trusted-proxy.cjs server.js`. Before
 * Next.js sees any request, `x-forwarded-for` is rewritten to exactly one
 * address (the resolved client) and `forwarded` / `x-real-ip` are removed, so a
 * client reaching this server directly cannot choose the address the backend
 * rate-limits on. Next.js only fills the header when it is absent and a route
 * handler cannot see the socket, hence the hook at the HTTP server level.
 * Not active under `next dev` (see docs/DEVELOPMENT.md).
 */
const http = require("node:http");
const {
  parseTrustedProxies,
  resolveClientAddress,
} = require("./client-address.cjs");

const INSTALLED = Symbol.for("eshop.trustedProxy.installed");

function install() {
  if (http.Server.prototype[INSTALLED]) return;
  // Throws at startup on `*` or a malformed entry.
  const isTrusted = parseTrustedProxies(process.env.TRUSTED_PROXY_ADDRESSES);
  const originalEmit = http.Server.prototype.emit;

  http.Server.prototype.emit = function emit(event, ...args) {
    if (event === "request") {
      const request = args[0];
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
