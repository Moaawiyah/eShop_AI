import { describe, expect, it } from "vitest";

import { formatVerifiedOn, httpsUrl, licenceInfo } from "./external";
import { EMPTY_STATE } from "./listing-state";
import { forProfile, isCatalogProfile } from "./profile";

describe("forProfile", () => {
  const rated = { ...EMPTY_STATE, ratingMin: 4, sort: "rating" as const };

  it("drops the rating filter and sort in realworld, keeping the rest", () => {
    const state = { ...rated, brands: ["apple"], q: "phone", page: 3 };
    expect(forProfile(state, "realworld")).toEqual({
      ...state,
      ratingMin: null,
      sort: null,
    });
  });

  it("keeps other sorts in realworld", () => {
    const state = { ...EMPTY_STATE, sort: "price_asc" as const };
    expect(forProfile(state, "realworld")).toEqual(state);
  });

  it("leaves the synthetic profile unchanged", () => {
    expect(forProfile(rated, "synthetic")).toBe(rated);
  });

  it("recognizes only the two profiles", () => {
    expect(isCatalogProfile("realworld")).toBe(true);
    expect(isCatalogProfile("synthetic")).toBe(true);
    expect(isCatalogProfile("other")).toBe(false);
    expect(isCatalogProfile(undefined)).toBe(false);
  });
});

describe("httpsUrl", () => {
  it("accepts https URLs only", () => {
    expect(httpsUrl("https://commons.wikimedia.org/wiki/File:A.jpg")).toBe(
      "https://commons.wikimedia.org/wiki/File:A.jpg",
    );
  });

  it.each([
    "http://example.com",
    "javascript:alert(1)",
    "data:text/html,x",
    "//example.com",
    "https://user:pw@example.com/",
    "not a url",
    "",
    null,
    undefined,
  ])("rejects %s", (value) => {
    expect(httpsUrl(value)).toBeNull();
  });
});

describe("licenceInfo", () => {
  it.each([
    [
      "cc0-1.0",
      "CC0 1.0",
      "https://creativecommons.org/publicdomain/zero/1.0/",
    ],
    [
      "CC0-1.0",
      "CC0 1.0",
      "https://creativecommons.org/publicdomain/zero/1.0/",
    ],
    ["cc-by-4.0", "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"],
    [
      "cc-by-sa-3.0",
      "CC BY-SA 3.0",
      "https://creativecommons.org/licenses/by-sa/3.0/",
    ],
  ])("links %s to its deed", (id, label, href) => {
    expect(licenceInfo(id)).toEqual({ label, href });
  });

  it("shows public domain as plain text", () => {
    expect(licenceInfo("public-domain")).toEqual({
      label: "Public domain",
      href: null,
    });
  });

  it.each(["proprietary", "cc-by-nc-4.0", "cc-by-4.0/../evil", "javascript:x"])(
    "never links the unknown licence %s",
    (id) => {
      expect(licenceInfo(id)).toEqual({ label: id, href: null });
    },
  );
});

describe("formatVerifiedOn", () => {
  it("formats an ISO date in UTC", () => {
    expect(formatVerifiedOn("2026-12-22")).toBe("December 22, 2026");
  });
  it("returns an unreadable value as written", () => {
    expect(formatVerifiedOn("soon")).toBe("soon");
  });
});
