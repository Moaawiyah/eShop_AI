import type { Metadata } from "next";
import { Suspense } from "react";

import { HeroSection } from "@/components/home/hero-section";
import {
  CategoriesSection,
  NewArrivalsSection,
} from "@/components/home/home-sections";
import { EMPTY_STATE } from "@/lib/catalog/listing-state";
import { topLevelMap } from "@/lib/catalog/category-tree";
import { fetchCategoryTree, fetchListing } from "@/lib/catalog/server";

// An absolute title avoids the "%s · eShop_AI" template on the home page.
export const metadata: Metadata = {
  title: { absolute: "eShop_AI · Electronics storefront demo" },
};

const NEW_ARRIVALS = 8;

/** A failed section shows an inline notice instead of breaking the page. */
async function orNull<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch {
    return null;
  }
}

/** The catalog sections: the only part of the home page that waits for the backend. */
async function HomeCatalog() {
  const [tree, arrivals] = await Promise.all([
    orNull(fetchCategoryTree),
    orNull(() =>
      fetchListing({ ...EMPTY_STATE, sort: "newest" }, NEW_ARRIVALS),
    ),
  ]);
  return (
    <>
      <CategoriesSection categories={tree?.items ?? null} />
      <NewArrivalsSection
        products={arrivals?.items ?? null}
        topLevel={tree ? topLevelMap(tree.items) : {}}
      />
    </>
  );
}

/**
 * The hero holds the LCP element and needs no data, so it is part of the first HTML chunk
 * instead of arriving behind a streamed Suspense reveal (SHOP-081). The placeholder reserves a
 * viewport of height so the footer does not shift when the sections arrive.
 */
export default function HomePage() {
  return (
    <>
      <HeroSection />
      <Suspense
        fallback={
          <div
            role="status"
            aria-live="polite"
            className="mx-auto min-h-dvh max-w-6xl px-4 py-12 sm:px-6"
          >
            <span className="sr-only">Loading products</span>
          </div>
        }
      >
        <HomeCatalog />
      </Suspense>
    </>
  );
}
