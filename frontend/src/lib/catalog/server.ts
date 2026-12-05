import "server-only";

import { cache } from "react";

import { serverApi } from "@/lib/api/server-client";

import { toApiQuery } from "./api-query";
import type { ListingState } from "./listing-state";

/** Server-side catalog reads through the single typed API client. */

export function fetchCategoryTree() {
  return serverApi.get("/api/v1/categories");
}

// `cache` dedupes the metadata and page reads within one request.
export const fetchCategory = cache((slug: string) =>
  serverApi.get("/api/v1/categories/{slug}", { path: { slug } }),
);

export const fetchProduct = cache((slug: string) =>
  serverApi.get("/api/v1/products/{slug}", { path: { slug } }),
);

/** Lists products; a non-empty `q` uses the search endpoint. */
export function fetchListing(state: ListingState, pageSize?: number) {
  const query = toApiQuery(state, pageSize);
  const { q } = query;
  if (typeof q === "string") {
    return serverApi.get("/api/v1/search", { query: { ...query, q } });
  }
  return serverApi.get("/api/v1/products", { query });
}
