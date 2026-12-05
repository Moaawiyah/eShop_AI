import type { Metadata } from "next";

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

export default async function HomePage() {
  const [tree, arrivals] = await Promise.all([
    orNull(fetchCategoryTree),
    orNull(() =>
      fetchListing({ ...EMPTY_STATE, sort: "newest" }, NEW_ARRIVALS),
    ),
  ]);
  return (
    <>
      <HeroSection />
      <CategoriesSection categories={tree?.items ?? null} />
      <NewArrivalsSection
        products={arrivals?.items ?? null}
        topLevel={tree ? topLevelMap(tree.items) : {}}
      />
    </>
  );
}
