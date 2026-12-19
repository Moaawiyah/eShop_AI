import { describe, expect, it } from "vitest";

import type { Facets } from "@/lib/api/models";

import { buildFilterChips } from "./chips";
import { EMPTY_STATE, type ListingState } from "./listing-state";

const FACETS: Facets = {
  categories: [],
  brands: [{ value: "vexel", label: "Vexel", count: 2 }],
  availability: [{ value: "in_stock", label: "In stock", count: 5 }],
  rating: [],
  price: { min_cents: 100, max_cents: 900 },
  attributes: [
    {
      key: "ram_gb",
      name: "Memory",
      data_type: "numeric",
      unit: "GB",
      values: [],
    },
  ],
};

const STATE: ListingState = {
  ...EMPTY_STATE,
  brands: ["vexel", "lumora"],
  availability: ["in_stock"],
  priceMinCents: 50000,
  ratingMin: 4,
  attrs: { ram_gb: { values: [], min: "8", max: "16" } },
  page: 3,
};

describe("buildFilterChips", () => {
  const route = { type: "category", slug: "laptops" } as const;
  const chips = buildFilterChips(route, STATE, FACETS);

  it("labels every active filter in words", () => {
    expect(chips.map((chip) => chip.label)).toEqual([
      "Brand: Vexel",
      "Brand: lumora",
      "In stock",
      "Price: $500.00 and up",
      "Rating: 4 stars & up",
      "Memory: 8–16 GB",
    ]);
  });

  it("uses the singular for a one-star minimum", () => {
    const labels = buildFilterChips(
      route,
      { ...EMPTY_STATE, ratingMin: 1 },
      FACETS,
    ).map((chip) => chip.label);
    expect(labels).toEqual(["Rating: 1 star & up"]);
  });

  it("builds removal links that drop only that filter and reset the page", () => {
    const brand = chips.find((chip) => chip.id === "brand:vexel");
    expect(brand?.removeHref).toBe(
      "/c/laptops?brand=lumora&availability=in_stock&price_min_cents=50000&rating_min=4&attr.ram_gb.min=8&attr.ram_gb.max=16",
    );
    const memory = chips.find((chip) => chip.id === "attr:ram_gb:range");
    expect(memory?.removeHref).not.toContain("ram_gb");
    expect(chips.every((chip) => !chip.removeHref.includes("page="))).toBe(
      true,
    );
  });

  it("shows the category as a chip on the search route only", () => {
    const state = { ...EMPTY_STATE, q: "tv", category: "oled-tvs" };
    const search = buildFilterChips({ type: "search" }, state, FACETS);
    expect(search).toEqual([
      {
        id: "category",
        label: "Category: Oled Tvs",
        removeHref: "/search?q=tv",
      },
    ]);
    expect(buildFilterChips(route, state, FACETS)).toEqual([]);
  });
});
