import { ProductGrid } from "@/components/catalog/product-grid";
import type { CategoryRef, ProductList } from "@/lib/api/models";
import {
  activeFilterCount,
  listingHref,
  withPage,
  type ListingRoute,
  type ListingState,
} from "@/lib/catalog/listing-state";

import { ListingMessage } from "./listing-message";
import { Pagination } from "./pagination";

type ListingResultsProps = {
  route: ListingRoute;
  state: ListingState;
  data: ProductList;
  clearAllHref: string;
  topLevel?: Readonly<Record<string, CategoryRef>>;
};

/** The product grid with pagination, or the matching empty state. */
/** Cards visible without scrolling on a phone and a laptop; their images are the LCP candidates. */
const ABOVE_THE_FOLD_CARDS = 4;

export function ListingResults({
  route,
  state,
  data,
  clearAllHref,
  topLevel,
}: ListingResultsProps) {
  const { items, pagination } = data;
  if (items.length > 0) {
    return (
      <>
        <ProductGrid
          products={items}
          label="Products"
          topLevel={topLevel}
          wide
          eagerImages={ABOVE_THE_FOLD_CARDS}
        />
        <Pagination
          page={pagination.page}
          totalPages={pagination.total_pages}
          hrefFor={(page) => listingHref(route, withPage(state, page))}
        />
      </>
    );
  }
  if (pagination.total_items > 0) {
    return (
      <ListingMessage
        title="That page is out of range"
        action={{
          href: listingHref(route, withPage(state, 1)),
          label: "Go to the first page",
        }}
      >
        <p>There are no products on this page.</p>
      </ListingMessage>
    );
  }
  if (activeFilterCount(state) > 0) {
    return (
      <ListingMessage
        title="No products match your filters"
        action={{ href: clearAllHref, label: "Clear all filters" }}
      >
        <p>Try removing a filter or widening the price range.</p>
      </ListingMessage>
    );
  }
  return (
    <ListingMessage
      title={
        state.q === ""
          ? "No products here yet"
          : `No products match “${state.q}”`
      }
      action={
        route.type === "search"
          ? { href: "/", label: "Back to home" }
          : undefined
      }
    >
      <p>
        {state.q === ""
          ? "Check back soon or browse another category."
          : "Check the spelling or try fewer or different words."}
      </p>
    </ListingMessage>
  );
}
