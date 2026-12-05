import { describe, expect, it } from "vitest";

import { EMPTY_STATE, parseListingState } from "./listing-state";
import { isValidSlug } from "./slug";

describe("isValidSlug", () => {
  it("accepts the backend slug format", () => {
    for (const slug of [
      "laptops",
      "gaming-laptops",
      "vexel-strider-15",
      "a1",
    ]) {
      expect(isValidSlug(slug)).toBe(true);
    }
  });

  it("rejects dot segments, encodings, case, separators and odd characters", () => {
    for (const slug of [
      "",
      ".",
      "..",
      "%2e%2e",
      "%2E",
      "../x",
      "a/b",
      "a\\b",
      "Laptops",
      "a b",
      "-a",
      "a-",
      "a--b",
      "a_b",
      "é",
      "a".repeat(121),
    ]) {
      expect(isValidSlug(slug)).toBe(false);
    }
  });

  it("drops an invalid category from listing URLs instead of forwarding it", () => {
    expect(parseListingState({ category: ".." }).category).toBeNull();
    expect(parseListingState({ category: "Laptops" }).category).toBeNull();
    expect(parseListingState({ category: "laptops" }).category).toBe("laptops");
    expect(parseListingState({ category: "%2e%2e" })).toEqual(EMPTY_STATE);
  });
});
