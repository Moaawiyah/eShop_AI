import type { Metadata } from "next";
import { Suspense } from "react";

import { HeroActions } from "@/components/home/hero-actions";
import { HeroSection } from "@/components/home/hero-section";
import {
  CategoriesSection,
  ProductsSection,
} from "@/components/home/home-sections";
import { loadAssistantFlag } from "@/lib/assistant/flag";
import { EMPTY_STATE } from "@/lib/catalog/listing-state";
import { topLevelMap } from "@/lib/catalog/category-tree";
import { fetchCategoryTree, fetchListing } from "@/lib/catalog/server";

// An absolute title avoids the "%s · eShop_AI" template on the home page.
export const metadata: Metadata = {
  title: { absolute: "eShop_AI · Electronics storefront demo" },
};

const SHELF_SIZE = 8;

/** The shelf's views, in the API's own sort orders. */
const VIEWS = [
  { value: "newest", label: "New" },
  { value: "rating", label: "Top rated" },
  { value: "price_asc", label: "Lowest price" },
] as const;

/** A failed section shows an inline notice instead of breaking the page. */
async function orNull<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch {
    return null;
  }
}

async function LiveHeroActions() {
  return <HeroActions assistant={(await loadAssistantFlag()) === true} />;
}

/** The catalog sections. They and the hero's buttons wait for the backend, nothing else does. */
async function HomeCatalog() {
  const [tree, views] = await Promise.all([
    orNull(fetchCategoryTree),
    Promise.all(
      VIEWS.map(async ({ value, label }) => {
        const listing = await orNull(() =>
          fetchListing({ ...EMPTY_STATE, sort: value }, SHELF_SIZE),
        );
        return { value, label, products: listing?.items ?? null };
      }),
    ),
  ]);
  return (
    <>
      <CategoriesSection categories={tree?.items ?? null} />
      <ProductsSection
        views={views}
        topLevel={tree ? topLevelMap(tree.items) : {}}
      />
    </>
  );
}

/**
 * The hero holds the LCP element and needs no data for it, so it is part of the first HTML chunk
 * instead of arriving behind a streamed Suspense reveal (SHOP-081). The placeholder reserves a
 * viewport of height so the footer does not shift when the sections arrive.
 */
export default function HomePage() {
  return (
    <>
      <HeroSection
        actions={
          <Suspense fallback={<HeroActions />}>
            <LiveHeroActions />
          </Suspense>
        }
      />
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
