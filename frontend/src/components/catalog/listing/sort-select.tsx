"use client";

import { useId } from "react";

import { useIsRealworld } from "@/components/catalog/profile-context";
import {
  effectiveSort,
  withFilters,
  type ListingRoute,
  type ListingState,
  type SortKey,
} from "@/lib/catalog/listing-state";

import { useListingNavigation } from "./use-listing-navigation";

const LABELS: Record<SortKey, string> = {
  relevance: "Relevance",
  newest: "Newest",
  price_asc: "Price: low to high",
  price_desc: "Price: high to low",
  rating: "Top rated",
};

type SortSelectProps = { route: ListingRoute; state: ListingState };

export function SortSelect({ route, state }: SortSelectProps) {
  const id = useId();
  const { go } = useListingNavigation(route);
  const realworld = useIsRealworld();
  const hasQuery = state.q !== "";
  const options = (Object.keys(LABELS) as SortKey[]).filter(
    (key) =>
      (key !== "relevance" || hasQuery) && !(realworld && key === "rating"),
  );
  const fallback: SortKey = hasQuery ? "relevance" : "newest";
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="text-sm text-muted-foreground">
        Sort by
      </label>
      <select
        id={id}
        value={effectiveSort(state)}
        onChange={(event) => {
          const value = event.target.value as SortKey;
          go(withFilters(state, { sort: value === fallback ? null : value }));
        }}
        className="h-9 rounded-lg border border-input bg-background px-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30"
      >
        {options.map((key) => (
          <option key={key} value={key}>
            {LABELS[key]}
          </option>
        ))}
      </select>
    </div>
  );
}
