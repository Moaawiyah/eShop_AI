import type { AttributeQuery, QueryParams } from "@/lib/api/types";

import { PAGE_SIZE, type ListingState } from "./listing-state";

export type ProductsQuery = QueryParams<"/api/v1/products"> & AttributeQuery;

/** Maps listing state to API query parameters (attributes need a category). */
export function toApiQuery(
  state: ListingState,
  pageSize: number = PAGE_SIZE,
  options: { hasPhoto?: boolean } = {},
): ProductsQuery {
  const query: ProductsQuery = {
    page: state.page,
    page_size: pageSize,
    q: state.q === "" ? undefined : state.q,
    category: state.category ?? undefined,
    brand: state.brands.length > 0 ? state.brands : undefined,
    availability:
      state.availability.length > 0 ? state.availability : undefined,
    price_min_cents: state.priceMinCents ?? undefined,
    price_max_cents: state.priceMaxCents ?? undefined,
    rating_min: state.ratingMin ?? undefined,
    sort: state.sort ?? undefined,
    has_photo: options.hasPhoto ? true : undefined,
  };
  if (state.category) {
    for (const [key, filter] of Object.entries(state.attrs)) {
      if (filter.values.length > 0) query[`attr.${key}`] = filter.values;
      if (filter.min !== null) query[`attr.${key}.min`] = filter.min;
      if (filter.max !== null) query[`attr.${key}.max`] = filter.max;
    }
  }
  return query;
}
