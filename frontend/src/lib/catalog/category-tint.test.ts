import { existsSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { categoryTint, isDepartment } from "./category-tint";

describe("category tint", () => {
  it("gives every department its own tint and an existing drawing", () => {
    const slugs = [
      "laptops-computers",
      "smartphones-tablets",
      "tvs-monitors",
      "gaming-consoles-accessories",
      "computer-components",
      "storage-networking",
      "audio",
      "electronics-accessories",
    ];
    expect(new Set(slugs.map(categoryTint)).size).toBe(slugs.length);
    for (const slug of slugs) {
      expect(existsSync(`public/demo/placeholders/${slug}.svg`)).toBe(true);
    }
  });

  it("stays neutral for unknown, missing and inherited names", () => {
    for (const slug of ["garden", undefined, "constructor", "toString"]) {
      expect(categoryTint(slug)).toBe("muted");
      expect(isDepartment(slug)).toBe(false);
    }
  });
});
