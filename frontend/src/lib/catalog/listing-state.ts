import type { Availability } from "@/lib/api/models";

import { isValidSlug } from "./slug";

/**
 * Search, filter, sort and page state of a listing. It is the single source
 * of truth and lives in the URL query string (FR-SRCH-007, AC-008).
 *
 * Longer than the ~150-line guideline on purpose: parsing (untrusted URL
 * input) and serialization must stay side by side so the round trip that
 * AC-008 depends on is reviewed and tested as one unit.
 */
export type SortKey =
  "relevance" | "newest" | "price_asc" | "price_desc" | "rating";

export type AttributeFilter = {
  /** Selected facet values (text and boolean attributes). */
  values: string[];
  /** Numeric bounds, kept as validated numeric strings. */
  min: string | null;
  max: string | null;
};

export type ListingState = {
  q: string;
  category: string | null;
  brands: string[];
  availability: Availability[];
  priceMinCents: number | null;
  priceMaxCents: number | null;
  ratingMin: number | null;
  attrs: Record<string, AttributeFilter>;
  sort: SortKey | null;
  page: number;
};

export type RawParams = Record<string, string | string[] | undefined>;

export const PAGE_SIZE = 12;
/** The API rejects `page * page_size` above this. */
export const MAX_RESULTS = 10_000;
export const MAX_PAGE = Math.floor(MAX_RESULTS / PAGE_SIZE);

export const SORT_KEYS: readonly SortKey[] = [
  "relevance",
  "newest",
  "price_asc",
  "price_desc",
  "rating",
];
const AVAILABILITIES: readonly Availability[] = [
  "in_stock",
  "low_stock",
  "out_of_stock",
];
const NUMBER = /^-?\d{1,12}(\.\d{1,6})?$/;
const ATTRIBUTE_PARAM = /^attr\.([A-Za-z0-9_]{1,64})(?:\.(min|max))?$/;
const MAX_VALUES = 50;
const MAX_TEXT = 200;

export const EMPTY_STATE: ListingState = {
  q: "",
  category: null,
  brands: [],
  availability: [],
  priceMinCents: null,
  priceMaxCents: null,
  ratingMin: null,
  attrs: {},
  sort: null,
  page: 1,
};

function all(raw: string | string[] | undefined): string[] {
  const list = raw === undefined ? [] : Array.isArray(raw) ? raw : [raw];
  return list.filter((item) => item !== "" && item.length <= MAX_TEXT);
}

function unique(items: string[]): string[] {
  return [...new Set(items)].sort().slice(0, MAX_VALUES);
}

function first(raw: string | string[] | undefined): string | null {
  return all(raw)[0] ?? null;
}

function validSlug(value: string | null): string | null {
  return value !== null && isValidSlug(value) ? value : null;
}

function cents(raw: string | string[] | undefined): number | null {
  const text = first(raw);
  return text !== null && /^\d{1,9}$/.test(text) ? Number(text) : null;
}

function parseAttributes(raw: RawParams): Record<string, AttributeFilter> {
  const attrs: Record<string, AttributeFilter> = {};
  for (const [name, value] of Object.entries(raw)) {
    const match = ATTRIBUTE_PARAM.exec(name);
    if (!match) continue;
    const [, key = "", bound] = match;
    const entry = (attrs[key] ??= { values: [], min: null, max: null });
    if (bound === undefined) {
      entry.values = unique(all(value));
    } else {
      const text = first(value);
      entry[bound as "min" | "max"] =
        text !== null && NUMBER.test(text) ? text : null;
    }
  }
  return Object.fromEntries(
    Object.entries(attrs).filter(
      ([, f]) => f.values.length > 0 || f.min !== null || f.max !== null,
    ),
  );
}

/** Reads listing state from untrusted query parameters; unknown input is dropped. */
export function parseListingState(raw: RawParams): ListingState {
  const sort = first(raw.sort);
  const rating = first(raw.rating_min);
  const page = first(raw.page);
  const pageNumber = page !== null && /^\d{1,6}$/.test(page) ? Number(page) : 1;
  return {
    q: (first(raw.q) ?? "").trim(),
    category: validSlug(first(raw.category)),
    brands: unique(all(raw.brand)),
    availability: unique(all(raw.availability)).filter(
      (item): item is Availability =>
        (AVAILABILITIES as readonly string[]).includes(item),
    ),
    priceMinCents: cents(raw.price_min_cents),
    priceMaxCents: cents(raw.price_max_cents),
    ratingMin:
      rating !== null && /^[1-4]$/.test(rating) ? Number(rating) : null,
    attrs: parseAttributes(raw),
    sort: (SORT_KEYS as readonly (string | null)[]).includes(sort)
      ? (sort as SortKey)
      : null,
    page: Math.min(Math.max(pageNumber, 1), MAX_PAGE),
  };
}

/** The sort the API applies when none is given. */
export function effectiveSort(state: ListingState): SortKey {
  return state.sort ?? (state.q === "" ? "newest" : "relevance");
}

/** Canonical query string (stable order) for a state. */
export function toSearchParams(
  state: ListingState,
  options: { includeCategory: boolean },
): URLSearchParams {
  const params = new URLSearchParams();
  if (state.q !== "") params.set("q", state.q);
  if (options.includeCategory && state.category) {
    params.set("category", state.category);
  }
  for (const brand of state.brands) params.append("brand", brand);
  for (const item of state.availability) params.append("availability", item);
  if (state.priceMinCents !== null) {
    params.set("price_min_cents", String(state.priceMinCents));
  }
  if (state.priceMaxCents !== null) {
    params.set("price_max_cents", String(state.priceMaxCents));
  }
  if (state.ratingMin !== null)
    params.set("rating_min", String(state.ratingMin));
  for (const key of Object.keys(state.attrs).sort()) {
    const filter = state.attrs[key];
    if (!filter) continue;
    for (const value of filter.values) params.append(`attr.${key}`, value);
    if (filter.min !== null) params.set(`attr.${key}.min`, filter.min);
    if (filter.max !== null) params.set(`attr.${key}.max`, filter.max);
  }
  if (state.sort !== null) params.set("sort", state.sort);
  if (state.page > 1) params.set("page", String(state.page));
  return params;
}

export type ListingRoute =
  { type: "category"; slug: string } | { type: "search" };

/** The URL of a listing state on a route. */
export function listingHref(route: ListingRoute, state: ListingState): string {
  const base =
    route.type === "category"
      ? `/c/${encodeURIComponent(route.slug)}`
      : "/search";
  const query = toSearchParams(state, {
    includeCategory: route.type === "search",
  }).toString();
  return query === "" ? base : `${base}?${query}`;
}

/** Applies a filter change; any change except paging returns to page 1. */
export function withFilters(
  state: ListingState,
  patch: Partial<Omit<ListingState, "page">>,
): ListingState {
  return { ...state, ...patch, page: 1 };
}

export function withPage(state: ListingState, page: number): ListingState {
  return { ...state, page: Math.min(Math.max(page, 1), MAX_PAGE) };
}

export function withAttribute(
  state: ListingState,
  key: string,
  patch: Partial<AttributeFilter>,
): ListingState {
  const current = state.attrs[key] ?? { values: [], min: null, max: null };
  const next = { ...current, ...patch };
  const attrs = { ...state.attrs };
  if (next.values.length === 0 && next.min === null && next.max === null) {
    delete attrs[key];
  } else {
    attrs[key] = { ...next, values: unique(next.values) };
  }
  return withFilters(state, { attrs });
}

export function toggleValue(values: string[], value: string): string[] {
  return values.includes(value)
    ? values.filter((item) => item !== value)
    : unique([...values, value]);
}

/** Clears every filter but keeps the search text and the sort order. */
export function clearFilters(state: ListingState): ListingState {
  return { ...EMPTY_STATE, q: state.q, sort: state.sort };
}

export function activeFilterCount(state: ListingState): number {
  return (
    state.brands.length +
    state.availability.length +
    (state.priceMinCents !== null || state.priceMaxCents !== null ? 1 : 0) +
    (state.ratingMin !== null ? 1 : 0) +
    Object.values(state.attrs).reduce(
      (sum, f) =>
        sum + f.values.length + (f.min !== null || f.max !== null ? 1 : 0),
      0,
    )
  );
}
