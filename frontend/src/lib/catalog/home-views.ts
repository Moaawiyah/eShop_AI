import "server-only";

import type { ProductView } from "@/components/home/home-sections";

import { EMPTY_STATE, type SortKey } from "./listing-state";
import type { CatalogProfile } from "./profile";
import { fetchListing } from "./server";

const SHELF_SIZE = 8;

/** A featured shelf with fewer products than this falls back to the normal results. */
export const MIN_FEATURED = 4;

type View = { value: string; label: string; sort: SortKey; hasPhoto?: true };

/** The synthetic shelf's views, in the API's own sort orders. */
const SYNTHETIC_VIEWS: readonly View[] = [
  { value: "newest", label: "New", sort: "newest" },
  { value: "rating", label: "Top rated", sort: "rating" },
  { value: "price_asc", label: "Lowest price", sort: "price_asc" },
];

/** Realworld: no ratings, and products with a photograph come first (FR-IMP-027). */
const REALWORLD_VIEWS: readonly View[] = [
  { value: "featured", label: "Featured", sort: "newest", hasPhoto: true },
  { value: "newest", label: "New", sort: "newest" },
  { value: "price_asc", label: "Lowest price", sort: "price_asc" },
];

async function orNull<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch {
    return null;
  }
}

/** The home shelf's views; a failed view has `products: null`. */
export async function readHomeViews(
  profile: CatalogProfile,
): Promise<ProductView[]> {
  const views = profile === "realworld" ? REALWORLD_VIEWS : SYNTHETIC_VIEWS;
  const lists = await Promise.all(
    views.map(({ sort, hasPhoto }) =>
      orNull(() =>
        fetchListing({ ...EMPTY_STATE, sort }, SHELF_SIZE, { hasPhoto }),
      ),
    ),
  );
  const normal = lists[views.findIndex((view) => view.value === "newest")];
  return views.map(({ value, label, hasPhoto }, index) => {
    let listing = lists[index];
    if (hasPhoto && (listing?.items.length ?? 0) < MIN_FEATURED && normal) {
      listing = normal; // too few photographs yet: show the normal results
    }
    return { value, label, products: listing?.items ?? null };
  });
}
