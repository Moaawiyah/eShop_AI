import { createRequire } from "node:module";
import { describe, expect, it } from "vitest";

type Trust = (address: string) => boolean;
const { normalizeAddress, parseTrustedProxies, resolveClientAddress } =
  createRequire(import.meta.url)("./client-address.cjs") as {
    normalizeAddress: (raw: string) => string | null;
    parseTrustedProxies: (value?: string) => Trust;
    resolveClientAddress: (
      peer: string | undefined,
      forwardedFor: string | undefined,
      isTrusted: Trust,
    ) => string | null;
  };

const EDGE = "10.0.0.5";

describe("parseTrustedProxies", () => {
  it("trusts nobody by default", () => {
    for (const value of [undefined, "", "  , "]) {
      expect(parseTrustedProxies(value)("127.0.0.1")).toBe(false);
    }
  });

  it("accepts addresses, CIDR ranges and IPv6", () => {
    const trusted = parseTrustedProxies(
      "127.0.0.1, 10.1.0.0/16 ,2001:db8::1, fd00::/8",
    );
    expect(trusted("127.0.0.1")).toBe(true);
    expect(trusted("10.1.200.3")).toBe(true);
    expect(trusted("10.2.0.1")).toBe(false);
    expect(trusted("2001:db8::1")).toBe(true);
    expect(trusted("fd12::7")).toBe(true);
    expect(trusted("2001:db8::2")).toBe(false);
    expect(trusted("::ffff:127.0.0.1")).toBe(true);
  });

  it.each([
    "*",
    "10.0.0.1,*",
    "0.0.0.0/*",
    "garbage",
    "10.0.0.1/33",
    "::1/129",
    "10.0.0.0/x",
    "1.2.3.4/8/9",
  ])("refuses %s with a clear error", (value) => {
    expect(() => parseTrustedProxies(value)).toThrow(/TRUSTED_PROXY_ADDRESSES/);
  });
});

describe("normalizeAddress", () => {
  it("unwraps mapped IPv6 and ports, and rejects garbage", () => {
    expect(normalizeAddress("::ffff:1.2.3.4")).toBe("1.2.3.4");
    expect(normalizeAddress("::ffff:102:304")).toBe("1.2.3.4");
    expect(normalizeAddress("1.2.3.4:5555")).toBe("1.2.3.4");
    expect(normalizeAddress("[2001:db8::7]:80")).toBe("2001:db8::7");
    expect(normalizeAddress("not-an-ip")).toBeNull();
  });
});

describe("resolveClientAddress", () => {
  const trusted = parseTrustedProxies(`${EDGE},10.0.1.0/24`);

  it("uses the socket peer when there is no header", () => {
    expect(resolveClientAddress("198.51.100.9", undefined, trusted)).toBe(
      "198.51.100.9",
    );
    expect(resolveClientAddress(EDGE, undefined, trusted)).toBe(EDGE);
  });

  it("ignores a spoofed header from an untrusted peer", () => {
    expect(resolveClientAddress("198.51.100.9", "203.0.113.1", trusted)).toBe(
      "198.51.100.9",
    );
    expect(
      resolveClientAddress(
        "::ffff:198.51.100.9",
        "203.0.113.1, 10.0.0.5",
        trusted,
      ),
    ).toBe("198.51.100.9");
  });

  it("takes the address a trusted edge proxy appended", () => {
    expect(
      resolveClientAddress(EDGE, "203.0.113.50, 198.51.100.7", trusted),
    ).toBe("198.51.100.7");
  });

  it("skips several trusted hops", () => {
    expect(
      resolveClientAddress(
        "10.0.1.9",
        "203.0.113.50, 198.51.100.7, 10.0.0.5",
        trusted,
      ),
    ).toBe("198.51.100.7");
  });

  it("returns the leftmost entry when every entry is trusted", () => {
    expect(resolveClientAddress(EDGE, "10.0.1.1, 10.0.1.2", trusted)).toBe(
      "10.0.1.1",
    );
  });

  it("handles mapped IPv6 peers and entries", () => {
    expect(
      resolveClientAddress("::ffff:10.0.0.5", "::ffff:198.51.100.7", trusted),
    ).toBe("198.51.100.7");
  });

  it("stops at the relaying trusted hop on an unparseable entry", () => {
    expect(resolveClientAddress(EDGE, "bogus", trusted)).toBe(EDGE);
  });

  it("returns null when the peer is unknown", () => {
    expect(resolveClientAddress(undefined, "1.2.3.4", trusted)).toBeNull();
  });
});
