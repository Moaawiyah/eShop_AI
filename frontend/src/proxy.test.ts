import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { config, proxy } from "./proxy";

function run(url = "http://localhost:3000/") {
  return proxy(new NextRequest(url));
}

describe("proxy (CSP nonce)", () => {
  it("sets a CSP whose script-src carries the request nonce and no unsafe-inline", () => {
    const csp = run().headers.get("content-security-policy") ?? "";
    const script = csp.split("; ").find((d) => d.startsWith("script-src "));
    expect(script).toMatch(/'nonce-[A-Za-z0-9+/=]{16,}'/);
    expect(script).toContain("'strict-dynamic'");
    expect(script).not.toContain("unsafe-inline");
  });

  it("forwards the same nonce to the render through request headers", () => {
    const response = run();
    const csp = response.headers.get("content-security-policy") ?? "";
    // NextResponse.next({ request }) exposes overridden request headers this way.
    const forwarded = response.headers.get("x-middleware-request-x-nonce");
    expect(forwarded).toBeTruthy();
    expect(csp).toContain(`'nonce-${forwarded}'`);
    expect(
      response.headers.get("x-middleware-request-content-security-policy"),
    ).toBe(csp);
  });

  it("uses a new nonce for every request", () => {
    const nonce = () => run().headers.get("x-middleware-request-x-nonce");
    expect(nonce()).not.toBe(nonce());
  });

  it("skips static assets, the API proxy and prefetches", () => {
    const rule = config.matcher[0];
    expect(rule?.source).toContain("_next/static");
    expect(rule?.source).toContain("api/");
    expect(rule?.missing?.map((m) => m.key)).toContain("next-router-prefetch");
  });
});
