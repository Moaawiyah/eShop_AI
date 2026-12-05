import { describe, expect, it } from "vitest";

import { toApiQuery } from "./api-query";
import {
  EMPTY_STATE,
  MAX_PAGE,
  activeFilterCount,
  clearFilters,
  effectiveSort,
  listingHref,
  parseListingState,
  toSearchParams,
  withAttribute,
  withFilters,
  withPage,
} from "./listing-state";

const FULL =
  "q=laptop&brand=lumora&brand=vexel&availability=in_stock&price_min_cents=50000&price_max_cents=200000&rating_min=3&attr.cpu=Lumora+L5&attr.ram_gb.min=8&attr.ram_gb.max=32&sort=price_asc&page=3";

function parse(query: string) {
  const raw: Record<string, string[]> = {};
  for (const [key, value] of new URLSearchParams(query)) {
    (raw[key] ??= []).push(value);
  }
  return parseListingState(raw);
}

describe("listing state URL serialization", () => {
  it("round-trips a full state (AC-008)", () => {
    const state = parse(FULL);
    expect(state.brands).toEqual(["lumora", "vexel"]);
    expect(state.attrs).toEqual({
      cpu: { values: ["Lumora L5"], min: null, max: null },
      ram_gb: { values: [], min: "8", max: "32" },
    });
    const text = toSearchParams(state, { includeCategory: true }).toString();
    expect(parse(text)).toEqual(state);
    expect(text).toBe(
      toSearchParams(parse(text), { includeCategory: true }).toString(),
    );
  });

  it("reads repeated parameters from arrays", () => {
    const state = parseListingState({
      brand: ["b", "a", "a"],
      availability: "in_stock",
    });
    expect(state.brands).toEqual(["a", "b"]);
    expect(state.availability).toEqual(["in_stock"]);
  });

  it("drops invalid and unknown input instead of forwarding it", () => {
    const state = parse(
      "sort=bogus&page=-2&rating_min=9&price_min_cents=abc&availability=exact_count&attr.ram_gb.min=x&foo=bar&attr.=1",
    );
    expect(state).toEqual(EMPTY_STATE);
  });

  it("clamps the page to what the API accepts", () => {
    expect(parse("page=0").page).toBe(1);
    expect(parse("page=999999").page).toBe(MAX_PAGE);
    expect(withPage(EMPTY_STATE, 5).page).toBe(5);
  });

  it("omits the default page and keeps category out of category routes", () => {
    const state = { ...EMPTY_STATE, category: "laptops", q: "x" };
    expect(listingHref({ type: "category", slug: "laptops" }, state)).toBe(
      "/c/laptops?q=x",
    );
    expect(listingHref({ type: "search" }, state)).toBe(
      "/search?q=x&category=laptops",
    );
    expect(listingHref({ type: "search" }, EMPTY_STATE)).toBe("/search");
  });
});

describe("filter changes", () => {
  it("resets the page to 1 for every filter change", () => {
    const state = parse("page=4");
    expect(withFilters(state, { brands: ["a"] }).page).toBe(1);
    expect(withAttribute(state, "cpu", { values: ["x"] }).page).toBe(1);
  });

  it("removes an attribute filter once it is empty", () => {
    const state = withAttribute(EMPTY_STATE, "ram_gb", { min: "8" });
    expect(Object.keys(state.attrs)).toEqual(["ram_gb"]);
    expect(
      Object.keys(withAttribute(state, "ram_gb", { min: null }).attrs),
    ).toEqual([]);
  });

  it("clears filters but keeps the query and sort", () => {
    const cleared = clearFilters(parse(FULL));
    expect(cleared).toEqual({ ...EMPTY_STATE, q: "laptop", sort: "price_asc" });
    expect(activeFilterCount(parse(FULL))).toBe(7);
    expect(activeFilterCount(cleared)).toBe(0);
  });

  it("defaults the sort to relevance with a query, otherwise newest", () => {
    expect(effectiveSort(EMPTY_STATE)).toBe("newest");
    expect(effectiveSort({ ...EMPTY_STATE, q: "tv" })).toBe("relevance");
    expect(effectiveSort({ ...EMPTY_STATE, sort: "rating" })).toBe("rating");
  });
});

describe("toApiQuery", () => {
  it("maps state to API parameters including attribute keys", () => {
    const query = toApiQuery({ ...parse(FULL), category: "laptops" });
    expect(query).toMatchObject({
      q: "laptop",
      category: "laptops",
      brand: ["lumora", "vexel"],
      price_min_cents: 50000,
      rating_min: 3,
      sort: "price_asc",
      page: 3,
      page_size: 12,
      "attr.cpu": ["Lumora L5"],
      "attr.ram_gb.min": "8",
      "attr.ram_gb.max": "32",
    });
  });

  it("never sends attribute filters without a category (the API rejects them)", () => {
    const query = toApiQuery(parse(FULL));
    expect(Object.keys(query).some((key) => key.startsWith("attr."))).toBe(
      false,
    );
  });
});
