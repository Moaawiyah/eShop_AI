import { describe, expect, it } from "vitest";

import {
  ConfigurationError,
  getCatalogProfile,
  getServerConfig,
} from "./server";

describe("getCatalogProfile", () => {
  it("defaults to synthetic when unset or blank", () => {
    expect(getCatalogProfile({})).toBe("synthetic");
    expect(getCatalogProfile({ CATALOG_PROFILE: "  " })).toBe("synthetic");
    expect(getServerConfig({}).catalogProfile).toBe("synthetic");
  });

  it("accepts both profiles and reads the environment at call time", () => {
    const env: Record<string, string | undefined> = {};
    expect(getCatalogProfile(env)).toBe("synthetic");
    env.CATALOG_PROFILE = "realworld";
    expect(getCatalogProfile(env)).toBe("realworld");
    expect(getServerConfig(env).catalogProfile).toBe("realworld");
    env.CATALOG_PROFILE = " synthetic ";
    expect(getCatalogProfile(env)).toBe("synthetic");
  });

  it.each(["Realworld", "real", "demo", "synthetic,realworld", "1"])(
    "rejects %s without echoing it",
    (value) => {
      try {
        getCatalogProfile({ CATALOG_PROFILE: value });
        expect.unreachable();
      } catch (error) {
        expect(error).toBeInstanceOf(ConfigurationError);
        expect((error as Error).message).toContain("CATALOG_PROFILE");
        expect((error as Error).message).not.toContain(`'${value}'`);
      }
    },
  );
});
