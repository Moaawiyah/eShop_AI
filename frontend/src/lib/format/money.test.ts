import { describe, expect, it } from "vitest";

import { centsToDollarInput, formatUsd, parseDollarsToCents } from "./money";

describe("formatUsd", () => {
  it("formats integer cents as en-US USD", () => {
    expect(formatUsd(0)).toBe("$0.00");
    expect(formatUsd(5)).toBe("$0.05");
    expect(formatUsd(149999)).toBe("$1,499.99");
    expect(formatUsd(100)).toBe("$1.00");
    expect(formatUsd(-250)).toBe("-$2.50");
  });

  it("rejects non-integer money", () => {
    expect(() => formatUsd(10.5)).toThrow(RangeError);
    expect(() => formatUsd(Number.NaN)).toThrow(RangeError);
  });
});

describe("dollar input conversion", () => {
  it("parses dollars to cents without float error", () => {
    expect(parseDollarsToCents("12")).toBe(1200);
    expect(parseDollarsToCents("12.5")).toBe(1250);
    expect(parseDollarsToCents("0.07")).toBe(7);
    expect(parseDollarsToCents(" 19.99 ")).toBe(1999);
  });

  it("rejects invalid input", () => {
    for (const text of ["", "abc", "-5", "1.234", "1,000", "1e3", "."]) {
      expect(parseDollarsToCents(text)).toBeNull();
    }
  });

  it("round-trips cents through the input representation", () => {
    for (const cents of [0, 7, 100, 1250, 149999]) {
      expect(parseDollarsToCents(centsToDollarInput(cents))).toBe(cents);
    }
    expect(centsToDollarInput(1200)).toBe("12");
  });
});
