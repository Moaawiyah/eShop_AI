import "server-only";

import { cacheLife } from "next/cache";
import { cache } from "react";

import { ApiError } from "@/lib/api/errors";
import type { CategoryRef } from "@/lib/api/models";
import { serverApi, serverApiForVisitor } from "@/lib/api/server-client";

import { getCatalogProfile } from "@/lib/config/server";

import { toApiQuery } from "./api-query";
import { topLevelMap } from "./category-tree";
import type { ListingState } from "./listing-state";
import { forProfile } from "./profile";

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

const readCategoryTree = () => serverApi.get("/api/v1/categories");

async function cachedCategoryTree() {
  "use cache";
  const tree = await readCategoryTree();
  cacheLife(tree.items.length > 0 ? CATEGORY_TREE_CACHE : PUBLIC_CATALOG_CACHE);
  return tree;
}

/**
 * An empty catalog is the state before the first data load, and the container health check
 * already renders the home page in that state (SHOP-083). So an empty answer from the cache is
 * never trusted: it is confirmed by an uncached read, and the catalog appears with the first
 * request after the load. Filled answers are cached as usual.
 */
async function confirmEmpty<T>(
  cached: T,
  isEmpty: (value: T) => boolean,
  read: () => Promise<T>,
): Promise<T> {
  return isEmpty(cached) ? read() : cached;
}

export const fetchCategoryTree = cache(async () =>
  building()
    ? readCategoryTree()
    : confirmEmpty(
        await cachedCategoryTree(),
        (tree) => tree.items.length === 0,
        readCategoryTree,
      ),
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
/**
 * An error thrown inside a cache function loses its class on the way out, so the expected
 * "no such slug" answers (404, 422) are returned as a value and thrown again outside.
 */
type Answer<T> = { data: T } | { status: 404 | 422 };

async function answer<T>(read: () => Promise<T>): Promise<Answer<T>> {
  try {
    return { data: await read() };
  } catch (error) {
    if (
      error instanceof ApiError &&
      (error.status === 404 || error.status === 422)
    ) {
      return { status: error.status };
    }
    throw error;
  }
}

export function unwrap<T>(result: Answer<T>): T {
  if ("data" in result) return result.data;
  throw new ApiError({
    status: result.status,
    code: result.status === 404 ? "not_found" : "invalid_request",
    title: result.status === 404 ? "Not found" : "Invalid request",
    detail: "",
  });
}

async function cachedCategory(slug: string) {
  "use cache";
  cacheLife(PUBLIC_CATALOG_CACHE);
  return answer(() =>
    serverApi.get("/api/v1/categories/{slug}", { path: { slug } }),
  );
}

async function cachedProduct(slug: string) {
  "use cache";
  cacheLife(PUBLIC_CATALOG_CACHE);
  return answer(() =>
    serverApi.get("/api/v1/products/{slug}", { path: { slug } }),
  );
}

export const fetchCategory = cache((slug: string) =>
  building()
    ? serverApi.get("/api/v1/categories/{slug}", { path: { slug } })
    : cachedCategory(slug).then(unwrap),
);
export const fetchProduct = cache((slug: string) =>
  building()
    ? serverApi.get("/api/v1/products/{slug}", { path: { slug } })
    : cachedProduct(slug).then(unwrap),
);

async function cachedProducts(query: ReturnType<typeof toApiQuery>) {
  "use cache";
  cacheLife(PUBLIC_CATALOG_CACHE);
  return answer(() => serverApi.get("/api/v1/products", { query }));
}

/**
 * Lists products; a non-empty `q` uses the search endpoint, which is limited per visitor and
 * therefore called with the visitor's address and never cached.
 */
export async function fetchListing(
  state: ListingState,
  pageSize?: number,
  options?: { hasPhoto?: boolean },
) {
  // The realworld profile has no ratings; the API would answer 422, so they are dropped here too.
  const query = toApiQuery(
    forProfile(state, getCatalogProfile()),
    pageSize,
    options,
  );
  const { q } = query;
  if (typeof q === "string") {
    const api = await serverApiForVisitor();
    return api.get("/api/v1/search", { query: { ...query, q } });
  }
  const read = () => serverApi.get("/api/v1/products", { query });
  if (building()) return read();
  const listing = await cachedProducts(query).then(unwrap);
  // "No match" for a filter is an ordinary answer and stays cached; only "no products at all" is
  // confirmed, so filter combinations cannot be used to get past the cache.
  return confirmEmpty(
    listing,
    ({ pagination }) => isUnfiltered(query) && pagination.total_items === 0,
    read,
  );
}

const UNFILTERED_KEYS = new Set(["page", "page_size", "sort"]);

const isUnfiltered = (query: ReturnType<typeof toApiQuery>) =>
  Object.entries(query).every(
    ([key, value]) => value === undefined || UNFILTERED_KEYS.has(key),
  );
