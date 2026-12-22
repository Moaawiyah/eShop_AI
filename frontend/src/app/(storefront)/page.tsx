import type { Metadata } from "next";
import { Suspense } from "react";

import { HeroActions } from "@/components/home/hero-actions";
import { HeroSection } from "@/components/home/hero-section";
import {
  CategoriesSection,
  ProductsSection,
} from "@/components/home/home-sections";
import { loadAssistantFlag } from "@/lib/assistant/flag";
import { topLevelMap } from "@/lib/catalog/category-tree";
import { readHomeViews } from "@/lib/catalog/home-views";
import { fetchCategoryTree } from "@/lib/catalog/server";
import { getCatalogProfile } from "@/lib/config/server";

// An absolute title avoids the "%s · eShop_AI" template on the home page.
export const metadata: Metadata = {
  title: { absolute: "eShop_AI · Electronics storefront demo" },
};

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
    readHomeViews(getCatalogProfile()),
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
