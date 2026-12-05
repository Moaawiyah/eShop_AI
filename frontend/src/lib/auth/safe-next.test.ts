import { describe, expect, it } from "vitest";

import { safeNextPath } from "./safe-next";

describe("safeNextPath", () => {
  it.each([
    ["/account", "/account"],
    ["/p/some-product", "/p/some-product"],
    ["/search?q=phone&page=2", "/search?q=phone&page=2"],
    ["/c/laptops#top", "/c/laptops#top"],
    ["/%2F%2Fevil.example", "/%2F%2Fevil.example"], // encoded: still same-origin
  ])("keeps the same-origin path %s", (input, expected) => {
    expect(safeNextPath(input)).toBe(expected);
  });

  it("uses the first value of a repeated parameter", () => {
    expect(safeNextPath(["/compare", "//evil"])).toBe("/compare");
  });

  it.each([
    ["protocol-relative", "//evil.example"],
    ["protocol-relative with path", "//evil.example/account"],
    ["absolute http URL", "http://evil.example/account"],
    ["absolute https URL", "https://evil.example"],
    ["javascript scheme", "javascript:alert(1)"],
    ["data scheme", "data:text/html,x"],
    ["backslash host", "/\\evil.example"],
    ["double backslash", "\\\\evil.example"],
    ["backslash after path", "/account\\..\\evil"],
    ["relative without slash", "account"],
    ["tab-obfuscated //", "/\t/evil.example"],
    ["newline-obfuscated //", "/\n/evil.example"],
    ["space", "/ /evil.example"],
    ["control character", "/account\u0000"],
    ["empty", ""],
    ["sign-in loop", "/sign-in"],
    ["sign-in loop with query", "/sign-in?next=/account"],
    ["register loop", "/register"],
    ["too long", `/${"a".repeat(2100)}`],
  ])("rejects %s", (_name, input) => {
    expect(safeNextPath(input)).toBe("/account");
  });

  it("falls back for missing values and honours a custom fallback", () => {
    expect(safeNextPath(undefined)).toBe("/account");
    expect(safeNextPath(null)).toBe("/account");
    expect(safeNextPath([])).toBe("/account");
    expect(safeNextPath("//evil", "/")).toBe("/");
  });

  it("does not treat similarly named paths as auth pages", () => {
    expect(safeNextPath("/sign-in-help")).toBe("/sign-in-help");
  });
});
