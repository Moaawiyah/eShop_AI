import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { visitorAddress } from "./visitor-address";

const from = (value?: string) =>
  visitorAddress(new Headers(value ? { "x-forwarded-for": value } : {}));

describe("visitorAddress", () => {
  it("returns the one address the trusted-proxy boundary resolved", () => {
    expect(from("198.51.100.7")).toBe("198.51.100.7");
    expect(from("2001:db8::1")).toBe("2001:db8::1");
  });

  it("refuses anything the boundary could not have produced", () => {
    for (const value of [
      undefined,
      "203.0.113.1, 198.51.100.7",
      "unknown",
      "198.51.100.7:5000",
      "999.1.1.1",
      "for=198.51.100.7",
    ]) {
      expect(from(value)).toBeNull();
    }
  });
});
