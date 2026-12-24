"use client";

// Filter panel for listings (FR-SRCH-003 to 005). Slightly over the ~150-line
// guideline: one panel whose sections share the same URL-state helpers.

import Link from "next/link";

import type { AttributeFacet, Facets } from "@/lib/api/models";
import {
  listingHref,
  withAttribute,
  withFilters,
  type ListingRoute,
  type ListingState,
} from "@/lib/catalog/listing-state";
import {
  centsToDollarInput,
  formatUsd,
  parseDollarsToCents,
} from "@/lib/format/money";

import { useIsRealworld } from "@/components/catalog/profile-context";
import { FacetCheckboxGroup } from "./facet-checkbox-group";
import { RangeFilter } from "./range-filter";
import { RatingFilter } from "./rating-filter";
import { useListingNavigation } from "./use-listing-navigation";

type FilterPanelProps = {
  route: ListingRoute;
  state: ListingState;
  facets: Facets;
};

const NUMBER = /^-?\d{1,12}(\.\d{1,6})?$/;

function SubcategoryLinks({ route, state, facets }: FilterPanelProps) {
  if (facets.categories.length === 0) return null;
  return (
    <nav aria-labelledby="subcategory-heading">
      <h3 id="subcategory-heading" className="mb-2 text-sm font-semibold">
        {route.type === "category" ? "Subcategories" : "Categories"}
      </h3>
      <ul className="space-y-1">
        {facets.categories.map((item) => {
          const next =
            route.type === "category"
              ? listingHref(
                  { type: "category", slug: item.value },
                  withFilters(state, {}),
                )
              : listingHref(
                  route,
                  withFilters(state, { category: item.value, attrs: {} }),
                );
          return (
            <li key={item.value}>
              <Link
                href={next}
                className="flex min-h-8 items-center justify-between gap-2 rounded-md px-1 text-sm hover:text-primary hover:underline"
              >
                <span>{item.label}</span>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {item.count}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function AttributeFilter({
  facet,
  state,
  onChange,
}: {
  facet: AttributeFacet;
  state: ListingState;
  onChange: (next: ListingState) => void;
}) {
  const current = state.attrs[facet.key];
  if (facet.data_type !== "numeric") {
    return (
      <FacetCheckboxGroup
        legend={facet.name}
        options={facet.values}
        selected={current?.values ?? []}
        onChange={(values) =>
          onChange(withAttribute(state, facet.key, { values }))
        }
      />
    );
  }
  const min = current?.min ?? "";
  const max = current?.max ?? "";
  return (
    <RangeFilter
      key={`${facet.key}:${min}:${max}`}
      legend={facet.name}
      unit={facet.unit ?? undefined}
      min={min}
      max={max}
      isValid={(text) => NUMBER.test(text)}
      invalidMessage="Enter a number."
      onApply={(low, high) =>
        onChange(withAttribute(state, facet.key, { min: low, max: high }))
      }
    />
  );
}

/** Filter controls; every change navigates to a new URL (page resets to 1). */
export function FilterPanel(props: FilterPanelProps) {
  const { route, state, facets } = props;
  const { go, pending } = useListingNavigation(route);
  const realworld = useIsRealworld();
  const { min_cents: low, max_cents: high } = facets.price;
  const priceMin =
    state.priceMinCents === null ? "" : centsToDollarInput(state.priceMinCents);
  const priceMax =
    state.priceMaxCents === null ? "" : centsToDollarInput(state.priceMaxCents);

  return (
    <div aria-busy={pending} className="space-y-6">
      <SubcategoryLinks {...props} />
      <FacetCheckboxGroup
        legend="Brand"
        options={facets.brands}
        selected={state.brands}
        onChange={(brands) => go(withFilters(state, { brands }))}
      />
      <FacetCheckboxGroup
        legend="Availability"
        options={facets.availability}
        selected={state.availability}
        onChange={(values) =>
          go(
            withFilters(state, {
              availability: values as ListingState["availability"],
            }),
          )
        }
      />
      <div>
        <RangeFilter
          key={`price:${priceMin}:${priceMax}`}
          legend="Price"
          unit="USD"
          min={priceMin}
          max={priceMax}
          placeholderMin={
            low === null ? undefined : String(Math.floor(low / 100))
          }
          placeholderMax={
            high === null ? undefined : String(Math.ceil(high / 100))
          }
          isValid={(text) => parseDollarsToCents(text) !== null}
          invalidMessage="Enter an amount in dollars, for example 49.99."
          onApply={(a, b) =>
            go(
              withFilters(state, {
                priceMinCents: a === null ? null : parseDollarsToCents(a),
                priceMaxCents: b === null ? null : parseDollarsToCents(b),
              }),
            )
          }
        />
        {low !== null && high !== null ? (
          <p className="mt-1 text-xs text-muted-foreground">
            Available: {formatUsd(low)} to {formatUsd(high)}
          </p>
        ) : null}
      </div>
      {realworld ? null : (
        <RatingFilter
          options={facets.rating}
          selected={state.ratingMin}
          onChange={(ratingMin) => go(withFilters(state, { ratingMin }))}
        />
      )}
      {facets.attributes.map((facet) => (
        <AttributeFilter
          key={facet.key}
          facet={facet}
          state={state}
          onChange={go}
        />
      ))}
    </div>
  );
}
