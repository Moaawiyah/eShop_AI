import "server-only";

import { cacheLife } from "next/cache";
import { cache } from "react";

import type { CategoryRef } from "@/lib/api/models";
import { serverApi } from "@/lib/api/server-client";

import { toApiQuery } from "./api-query";
import { topLevelMap } from "./category-tree";
import type { ListingState } from "./listing-state";

/** Server-side catalog reads through the single typed API client. */

/**
 * Public catalog reads are cached for a few seconds (SHOP-081, LCP). They carry no user data
 * (`serverApi` forwards no cookies), so one entry serves every visitor; availability is a
 * category and is at most `PUBLIC_CATALOG_CACHE.expire` seconds old. A cache hit resolves
 * before the shell is flushed, so the page content is part of the first HTML chunk instead of
 * arriving behind the loading boundary. Failures are thrown, never cached. Keyword searches and
 * anything per user are not cached.
 */
export const PUBLIC_CATALOG_CACHE = { stale: 5, revalidate: 5, expire: 10 };

/**
 * While `next build` prerenders, nothing may be read or cached: the uncached call defers to
 * request time (its `no-store` fetch makes the component dynamic), as it did before caching.
 */
export const building = () =>
  process.env.NEXT_PHASE === "phase-production-build";

/** The category tree holds names only (no availability or price), so it may live longer. */
export const CATEGORY_TREE_CACHE = { stale: 60, revalidate: 60, expire: 300 };

async function cachedCategoryTree() {
  "use cache";
  cacheLife(CATEGORY_TREE_CACHE);
  return serverApi.get("/api/v1/categories");
}

export const fetchCategoryTree = cache(() =>
  building() ? serverApi.get("/api/v1/categories") : cachedCategoryTree(),
);

/** Leaf-to-top-level category map for compare toggles; empty when unavailable. */
export async function loadTopLevelMap(): Promise<Record<string, CategoryRef>> {
  try {
    return topLevelMap((await fetchCategoryTree()).items);
  } catch {
    return {};
  }
}

// `cache` dedupes the metadata and page reads within one request.
async function cachedCategory(slug: string) {
  "use cache";
  cacheLife(PUBLIC_CATALOG_CACHE);
  return serverApi.get("/api/v1/categories/{slug}", { path: { slug } });
}

async function cachedProduct(slug: string) {
  "use cache";
  cacheLife(PUBLIC_CATALOG_CACHE);
  return serverApi.get("/api/v1/products/{slug}", { path: { slug } });
}

export const fetchCategory = cache((slug: string) =>
  building()
    ? serverApi.get("/api/v1/categories/{slug}", { path: { slug } })
    : cachedCategory(slug),
);
export const fetchProduct = cache((slug: string) =>
  building()
    ? serverApi.get("/api/v1/products/{slug}", { path: { slug } })
    : cachedProduct(slug),
);

async function cachedProducts(query: ReturnType<typeof toApiQuery>) {
  "use cache";
  cacheLife(PUBLIC_CATALOG_CACHE);
  return serverApi.get("/api/v1/products", { query });
}

/** Lists products; a non-empty `q` uses the search endpoint. */
export function fetchListing(state: ListingState, pageSize?: number) {
  const query = toApiQuery(state, pageSize);
  const { q } = query;
  if (typeof q === "string") {
    return serverApi.get("/api/v1/search", { query: { ...query, q } });
  }
  return building()
    ? serverApi.get("/api/v1/products", { query })
    : cachedProducts(query);
}
