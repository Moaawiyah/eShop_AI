import type { AttributeFacet, Facets, FacetValue } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";
import { pluralize } from "@/lib/format/plural";

import {
  listingHref,
  toggleValue,
  withAttribute,
  withFilters,
  type ListingRoute,
  type ListingState,
} from "./listing-state";

export type FilterChip = { id: string; label: string; removeHref: string };

function labelOf(values: readonly FacetValue[], value: string): string {
  return values.find((item) => item.value === value)?.label ?? value;
}

function humanize(slug: string): string {
  return slug
    .split("-")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function range(min: string | null, max: string | null, unit: string): string {
  const suffix = unit === "" ? "" : ` ${unit}`;
  if (min !== null && max !== null) return `${min}–${max}${suffix}`;
  return min !== null ? `${min}${suffix} and up` : `up to ${max}${suffix}`;
}

function priceLabel(state: ListingState): string {
  const { priceMinCents: min, priceMaxCents: max } = state;
  if (min !== null && max !== null) {
    return `${formatUsd(min)}–${formatUsd(max)}`;
  }
  return min !== null
    ? `${formatUsd(min)} and up`
    : `up to ${formatUsd(max ?? 0)}`;
}

function attributeChips(
  route: ListingRoute,
  state: ListingState,
  attributes: readonly AttributeFacet[],
): FilterChip[] {
  return Object.entries(state.attrs).flatMap(([key, filter]) => {
    const facet = attributes.find((item) => item.key === key);
    const name = facet?.name ?? key;
    const chips = filter.values.map((value) => ({
      id: `attr:${key}:${value}`,
      label: `${name}: ${labelOf(facet?.values ?? [], value)}`,
      removeHref: listingHref(
        route,
        withAttribute(state, key, {
          values: toggleValue(filter.values, value),
        }),
      ),
    }));
    if (filter.min !== null || filter.max !== null) {
      chips.push({
        id: `attr:${key}:range`,
        label: `${name}: ${range(filter.min, filter.max, facet?.unit ?? "")}`,
        removeHref: listingHref(
          route,
          withAttribute(state, key, { min: null, max: null }),
        ),
      });
    }
    return chips;
  });
}

/** One removable chip per active filter, each with the URL that removes it. */
export function buildFilterChips(
  route: ListingRoute,
  state: ListingState,
  facets: Facets,
): FilterChip[] {
  const href = (patch: Partial<Omit<ListingState, "page">>) =>
    listingHref(route, withFilters(state, patch));
  const chips: FilterChip[] = [];
  if (route.type === "search" && state.category) {
    chips.push({
      id: "category",
      label: `Category: ${humanize(state.category)}`,
      removeHref: href({ category: null, attrs: {} }),
    });
  }
  for (const brand of state.brands) {
    chips.push({
      id: `brand:${brand}`,
      label: `Brand: ${labelOf(facets.brands, brand)}`,
      removeHref: href({ brands: toggleValue(state.brands, brand) }),
    });
  }
  for (const item of state.availability) {
    chips.push({
      id: `availability:${item}`,
      label: labelOf(facets.availability, item),
      removeHref: href({
        availability: toggleValue(
          state.availability,
          item,
        ) as ListingState["availability"],
      }),
    });
  }
  if (state.priceMinCents !== null || state.priceMaxCents !== null) {
    chips.push({
      id: "price",
      label: `Price: ${priceLabel(state)}`,
      removeHref: href({ priceMinCents: null, priceMaxCents: null }),
    });
  }
  if (state.ratingMin !== null) {
    chips.push({
      id: "rating",
      label: `Rating: ${state.ratingMin} ${pluralize(state.ratingMin, "star")} & up`,
      removeHref: href({ ratingMin: null }),
    });
  }
  return [...chips, ...attributeChips(route, state, facets.attributes)];
}
