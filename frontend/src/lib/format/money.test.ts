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

  it("is exact for amounts that float maths gets wrong", () => {
    expect(parseDollarsToCents("19.99")).toBe(1999);
    expect(parseDollarsToCents("0.1")).toBe(10);
    expect(parseDollarsToCents("0.29")).toBe(29);
    expect(parseDollarsToCents("1.15")).toBe(115);
    expect(parseDollarsToCents("4.35")).toBe(435);
    expect(parseDollarsToCents("0")).toBe(0);
  });

  it("rejects exponents, negatives, signs and more than 2 decimals", () => {
    for (const text of [
      "1e3",
      "1E3",
      "-0.5",
      "+5",
      "0.001",
      "19.999",
      "1.",
      "NaN",
      "Infinity",
      "0x10",
      "1 000",
    ]) {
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
