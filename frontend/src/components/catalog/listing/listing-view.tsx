import type { ReactNode } from "react";

import type { CategoryRef, ProductList } from "@/lib/api/models";
import { buildFilterChips } from "@/lib/catalog/chips";
import {
  clearFilters,
  listingHref,
  type ListingRoute,
  type ListingState,
} from "@/lib/catalog/listing-state";

import { ActiveFilters } from "./active-filters";
import { FilterPanel } from "./filter-panel";
import { ListingResults } from "./listing-results";
import { MobileFilters } from "./mobile-filters";
import { ResultSummary } from "./result-summary";
import { SortSelect } from "./sort-select";

type ListingViewProps = {
  route: ListingRoute;
  state: ListingState;
  data: ProductList;
  heading: ReactNode;
  breadcrumbs: ReactNode;
  topLevel?: Readonly<Record<string, CategoryRef>>;
};

/** Page body shared by the category and search routes (server component). */
export function ListingView({
  route,
  state,
  data,
  heading,
  breadcrumbs,
  topLevel,
}: ListingViewProps) {
  const clearAllHref = listingHref(route, clearFilters(state));
  const chips = buildFilterChips(route, state, data.facets);
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      {breadcrumbs}
      <div className="mt-4">{heading}</div>
      <div className="mt-8 grid gap-8 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <aside aria-label="Filters" className="hidden lg:block">
          <FilterPanel route={route} state={state} facets={data.facets} />
        </aside>
        <div className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <ResultSummary pagination={data.pagination} />
            <div className="flex items-center gap-3">
              <MobileFilters route={route} state={state} facets={data.facets} />
              <SortSelect route={route} state={state} />
            </div>
          </div>
          <ActiveFilters chips={chips} clearAllHref={clearAllHref} />
          <ListingResults
            route={route}
            state={state}
            data={data}
            clearAllHref={clearAllHref}
            topLevel={topLevel}
          />
        </div>
      </div>
    </div>
  );
}
