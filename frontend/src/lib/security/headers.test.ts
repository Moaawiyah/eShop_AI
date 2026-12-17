import { describe, expect, it } from "vitest";

import { contentSecurityPolicy, securityHeaders } from "./headers";

const NONCE = "dGVzdC1ub25jZQ==";

function directive(csp: string, name: string): string | undefined {
  return csp.split("; ").find((d) => d.startsWith(`${name} `));
}

describe("securityHeaders", () => {
  it("sets the static headers", () => {
    const find = (key: string) =>
      securityHeaders().find((h) => h.key === key)?.value;
    expect(find("X-Content-Type-Options")).toBe("nosniff");
    expect(find("X-Frame-Options")).toBe("DENY");
    expect(find("Referrer-Policy")).toBe("strict-origin-when-cross-origin");
    expect(find("Cross-Origin-Opener-Policy")).toBe("same-origin");
    expect(find("Permissions-Policy")).toBe(
      "camera=(), microphone=(), geolocation=()",
    );
  });

  it("leaves the per-request CSP to the proxy and HSTS to the TLS edge", () => {
    const keys = securityHeaders().map((h) => h.key);
    expect(keys).not.toContain("Content-Security-Policy");
    expect(keys).not.toContain("Strict-Transport-Security");
  });
});

describe("contentSecurityPolicy", () => {
  it("is strict in production: nonce and strict-dynamic, no script unsafe-inline", () => {
    const csp = contentSecurityPolicy({ dev: false, nonce: NONCE });
    expect(directive(csp, "script-src")).toBe(
      `script-src 'self' 'nonce-${NONCE}' 'strict-dynamic'`,
    );
    for (const expected of [
      "default-src 'self'",
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data: blob:",
      "font-src 'self'",
      "connect-src 'self'",
      "frame-ancestors 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "object-src 'none'",
    ]) {
      expect(csp.split("; ")).toContain(expected);
    }
    expect(directive(csp, "script-src")).not.toContain("unsafe-inline");
    expect(csp).not.toContain("unsafe-eval");
    expect(csp).not.toContain("ws:");
    expect(csp).not.toContain("upgrade-insecure-requests");
  });

  it("uses a different nonce for each value passed in", () => {
    expect(contentSecurityPolicy({ dev: false, nonce: "AAAA" })).toContain(
      "'nonce-AAAA'",
    );
    expect(contentSecurityPolicy({ dev: false, nonce: "BBBB" })).not.toContain(
      "'nonce-AAAA'",
    );
  });

  it("allows eval and WebSocket HMR only in development, still without unsafe-inline scripts", () => {
    const csp = contentSecurityPolicy({ dev: true, nonce: NONCE });
    const scriptSrc = directive(csp, "script-src");
    expect(scriptSrc).toContain("'unsafe-eval'");
    expect(scriptSrc).toContain(`'nonce-${NONCE}'`);
    expect(scriptSrc).not.toContain("unsafe-inline");
    expect(csp).toContain("connect-src 'self' ws:");
    expect(csp).toContain("frame-ancestors 'none'");
  });
});
