import { beforeEach, describe, expect, it, vi } from "vitest";

import { facets, pagination, product } from "./test-fixtures";

const fetchListing = vi.hoisted(() => vi.fn());
vi.mock("./server", () => ({ fetchListing }));

import { readHomeViews } from "./home-views";

const listing = (count: number) => ({
  items: Array.from({ length: count }, (_, i) =>
    product({ product_id: i + 1, slug: `p-${i}` }),
  ),
  pagination: pagination(),
  facets: facets(),
});

beforeEach(() => {
  fetchListing.mockReset();
});

describe("readHomeViews", () => {
  it("keeps today's synthetic views and never asks for photographs", async () => {
    fetchListing.mockResolvedValue(listing(2));
    const views = await readHomeViews("synthetic");
    expect(views.map((v) => v.label)).toEqual([
      "New",
      "Top rated",
      "Lowest price",
    ]);
    const sorts = fetchListing.mock.calls.map(([state]) => state.sort);
    expect(sorts).toEqual(["newest", "rating", "price_asc"]);
    for (const call of fetchListing.mock.calls) {
      expect(call[2]?.hasPhoto).toBeFalsy();
    }
  });

  it("features products with photographs in realworld, without a rating view", async () => {
    fetchListing.mockImplementation(
      async (_state, _size, options?: { hasPhoto?: boolean }) =>
        options?.hasPhoto ? listing(5) : listing(8),
    );
    const views = await readHomeViews("realworld");
    expect(views.map((v) => v.label)).toEqual([
      "Featured",
      "New",
      "Lowest price",
    ]);
    expect(views[0]?.products).toHaveLength(5);
    expect(fetchListing.mock.calls[0]?.[2]).toEqual({ hasPhoto: true });
    expect(fetchListing.mock.calls[0]?.[0].sort).toBe("newest");
    expect(
      fetchListing.mock.calls.some(([state]) => state.sort === "rating"),
    ).toBe(false);
  });

  it("falls back to the normal results with fewer than four photographs", async () => {
    fetchListing.mockImplementation(
      async (_state, _size, options?: { hasPhoto?: boolean }) =>
        options?.hasPhoto ? listing(3) : listing(8),
    );
    const views = await readHomeViews("realworld");
    expect(views[0]?.products).toHaveLength(8);
  });

  it("marks a failed view as unavailable instead of throwing", async () => {
    fetchListing.mockImplementation(() => {
      throw new Error("down");
    });
    const views = await readHomeViews("realworld");
    expect(views.map((v) => v.products)).toEqual([null, null, null]);
  });
});
