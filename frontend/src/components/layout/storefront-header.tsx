import { Suspense } from "react";

import { fetchCategoryTree } from "@/lib/catalog/server";

import { CartLink } from "@/components/cart/cart-link";

import { AccountArea } from "./account-area";
import { SiteHeader } from "./site-header";

/** The header navigation is optional: a failed read must not break pages. */
async function loadCategories() {
  try {
    return (await fetchCategoryTree()).items;
  } catch {
    return undefined;
  }
}

async function CategoryHeader() {
  return (
    <SiteHeader
      categories={await loadCategories()}
      account={<AccountArea />}
      cart={<CartLink />}
    />
  );
}

/** Server-only: streams the real category menu in over a menu-less header. */
export function StorefrontHeader() {
  return (
    <Suspense
      fallback={<SiteHeader account={<AccountArea />} cart={<CartLink />} />}
    >
      <CategoryHeader />
    </Suspense>
  );
}
