import { describe, expect, it } from "vitest";

import { countOf, pluralize } from "./plural";

describe("pluralize", () => {
  it.each([
    [0, "reviewers"],
    [1, "reviewer"],
    [2, "reviewers"],
    [3, "reviewers"],
    [1000, "reviewers"],
  ])("agrees with a count of %i", (count, expected) => {
    expect(pluralize(count, "reviewer")).toBe(expected);
  });

  it("accepts an irregular plural", () => {
    expect(pluralize(1, "category", "categories")).toBe("category");
    expect(pluralize(2, "category", "categories")).toBe("categories");
  });
});

describe("countOf", () => {
  it("joins the count and the agreeing noun", () => {
    expect(countOf(0, "reviewer")).toBe("0 reviewers");
    expect(countOf(1, "reviewer")).toBe("1 reviewer");
    expect(countOf(3, "reviewer")).toBe("3 reviewers");
  });
});
