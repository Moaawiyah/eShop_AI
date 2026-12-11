import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminLoading } from "@/components/admin/admin-loading";
import { AdminPage } from "@/components/admin/admin-page";
import { PageHeader } from "@/components/admin/page-header";
import { ProductsView } from "@/components/admin/products/products-view";
import { loadAdminAccess } from "@/lib/admin/access";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import {
  parseProductQuery,
  type ProductQuery,
} from "@/lib/admin/product-query";
import {
  fetchBrands,
  fetchCategories,
  fetchProducts,
} from "@/lib/admin/server";

export const metadata: Metadata = { title: "Products · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

/** Rendered only inside `AdminPage`, so nothing is fetched without permission. */
async function ProductsData({ query }: { query: ProductQuery }) {
  const [access, products, categories, brands] = await Promise.all([
    loadAdminAccess(),
    loadResult(() => fetchProducts(query)),
    loadResult(fetchCategories),
    loadResult(fetchBrands),
  ]);
  return (
    <ProductsView
      query={query}
      products={products}
      categories={categories}
      brands={brands}
      canWrite={hasPermission(access.permissions, "catalog.write")}
    />
  );
}

async function ProductsContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parseProductQuery(await searchParams);
  return (
    <AdminPage permission="catalog.read">
      <PageHeader title="Products">
        Search and manage products of every status.
      </PageHeader>
      <ProductsData query={query} />
    </AdminPage>
  );
}

export default function AdminProductsPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<AdminLoading />}>
      <ProductsContent searchParams={searchParams} />
    </Suspense>
  );
}
