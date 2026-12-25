import { describe, expect, it } from "vitest";

import nextConfig from "../../../next.config";

describe("next.config", () => {
  it("keeps the public /_next/image optimizer switched off", () => {
    expect(nextConfig.images?.unoptimized).toBe(true);
  });
});
