import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { get, visitorGet, cacheLife } = vi.hoisted(() => ({
  get: vi.fn(),
  visitorGet: vi.fn(),
  cacheLife: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({ cacheLife }));
vi.mock("@/lib/api/server-client", () => ({
  serverApi: { get },
  serverApiForVisitor: async () => ({ get: visitorGet }),
}));

import { EMPTY_STATE } from "./listing-state";
import {
  CATEGORY_TREE_CACHE,
  PUBLIC_CATALOG_CACHE,
  building,
  fetchCategoryTree,
  fetchListing,
  fetchProduct,
} from "./server";

describe("public catalog reads (SHOP-081, LCP)", () => {
  beforeEach(() => {
    get.mockReset();
    get.mockResolvedValue({ items: [] });
    visitorGet.mockReset();
    visitorGet.mockResolvedValue({ items: [] });
    cacheLife.mockReset();
  });
  afterEach(() => vi.unstubAllEnvs());

  it("never keeps availability longer than a few seconds", () => {
    expect(PUBLIC_CATALOG_CACHE.expire).toBeLessThanOrEqual(10);
    expect(PUBLIC_CATALOG_CACHE.revalidate).toBeLessThanOrEqual(
      PUBLIC_CATALOG_CACHE.expire,
    );
  });

  it("keeps the name-only category tree for minutes at most", () => {
    expect(CATEGORY_TREE_CACHE.expire).toBeLessThanOrEqual(300);
  });

  it("reads public data without any user input besides the arguments", async () => {
    await fetchProduct("a-product");
    expect(get).toHaveBeenCalledWith("/api/v1/products/{slug}", {
      path: { slug: "a-product" },
    });
    expect(cacheLife).toHaveBeenCalledWith(PUBLIC_CATALOG_CACHE);
  });

  it("sends keyword searches to the search endpoint and never caches them", async () => {
    await fetchListing({ ...EMPTY_STATE, q: "laptop" });
    expect(visitorGet.mock.calls[0]?.[0]).toBe("/api/v1/search");
    expect(get).not.toHaveBeenCalled(); // never the client without the visitor's address
    expect(cacheLife).not.toHaveBeenCalled();
  });

  it("caches category listings", async () => {
    await fetchListing({ ...EMPTY_STATE, category: "laptops" });
    expect(get.mock.calls[0]?.[0]).toBe("/api/v1/products");
    expect(cacheLife).toHaveBeenCalledOnce();
  });

  it("bypasses the cache while the production build prerenders", async () => {
    vi.stubEnv("NEXT_PHASE", "phase-production-build");
    expect(building()).toBe(true);
    await fetchListing({ ...EMPTY_STATE, category: "laptops" });
    await fetchCategoryTree();
    expect(get).toHaveBeenCalledTimes(2);
    expect(cacheLife).not.toHaveBeenCalled();
  });

  it("hands back unknown slugs as the original 404 outside the cache", async () => {
    const { ApiError } = await import("@/lib/api/errors");
    get.mockRejectedValue(
      new ApiError({
        status: 404,
        code: "not_found",
        title: "Not found",
        detail: "",
      }),
    );
    await expect(fetchProduct("missing")).rejects.toMatchObject({
      status: 404,
    });
    await expect(
      fetchListing({ ...EMPTY_STATE, category: "missing" }),
    ).rejects.toMatchObject({ status: 404 });
  });

  it("goes to the search endpoint on every keyword request, never to the cache", async () => {
    const state = { ...EMPTY_STATE, q: "laptop" };
    await fetchListing(state);
    await fetchListing(state);
    expect(visitorGet.mock.calls.map(([path]) => path)).toEqual([
      "/api/v1/search",
      "/api/v1/search",
    ]);
    expect(cacheLife).not.toHaveBeenCalled();
  });

  it.each([500, 503, 429])(
    "rethrows a %i answer instead of caching it",
    async (status) => {
      const { ApiError } = await import("@/lib/api/errors");
      get.mockRejectedValue(
        new ApiError({ status, code: "x", title: "x", detail: "" }),
      );
      await expect(fetchProduct("any")).rejects.toMatchObject({ status });
      await expect(
        fetchListing({ ...EMPTY_STATE, category: "laptops" }),
      ).rejects.toMatchObject({ status });
    },
  );

  describe("a catalog that was empty when it was cached (SHOP-083)", () => {
    const empty = { items: [], pagination: { total_items: 0 } };
    const filled = { items: [{ slug: "a" }], pagination: { total_items: 1 } };

    it("shows the categories with the first request after the data load", async () => {
      get.mockResolvedValueOnce(empty).mockResolvedValueOnce(filled);
      expect(await fetchCategoryTree()).toBe(filled);
      expect(cacheLife).toHaveBeenCalledExactlyOnceWith(PUBLIC_CATALOG_CACHE);
    });

    it("still answers empty when there are no categories", async () => {
      get.mockResolvedValue(empty);
      expect(await fetchCategoryTree()).toBe(empty);
    });

    it("reads filled categories once and keeps them for the usual time", async () => {
      get.mockResolvedValue(filled);
      expect(await fetchCategoryTree()).toBe(filled);
      expect(get).toHaveBeenCalledOnce();
      expect(cacheLife).toHaveBeenCalledExactlyOnceWith(CATEGORY_TREE_CACHE);
    });

    it("does not present a failed confirmation as an empty catalog", async () => {
      get
        .mockResolvedValueOnce(empty)
        .mockRejectedValueOnce(new Error("network"));
      await expect(fetchCategoryTree()).rejects.toThrow("network");
    });

    it("shows new products with the first request after the data load", async () => {
      get.mockResolvedValueOnce(empty).mockResolvedValueOnce(filled);
      const newest = { ...EMPTY_STATE, sort: "newest" as const };
      expect(await fetchListing(newest, 8)).toBe(filled);
    });

    it.each([
      ["a filter without matches", { ...EMPTY_STATE, brands: ["none"] }],
      ["an empty category", { ...EMPTY_STATE, category: "empty" }],
    ])("trusts the cache for %s", async (_, state) => {
      get.mockResolvedValue(empty);
      expect(await fetchListing(state)).toBe(empty);
      expect(get).toHaveBeenCalledOnce();
    });

    it("trusts the cache for a page past the end of a filled catalog", async () => {
      get.mockResolvedValue({ items: [], pagination: { total_items: 1 } });
      await fetchListing({ ...EMPTY_STATE, page: 999 });
      expect(get).toHaveBeenCalledOnce();
    });
  });

  it("failures propagate instead of being cached as empty results", async () => {
    get.mockRejectedValue(new Error("network"));
    await expect(fetchListing({ ...EMPTY_STATE })).rejects.toThrow("network");
  });
});
