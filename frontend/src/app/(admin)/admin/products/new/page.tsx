import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminLoading } from "@/components/admin/admin-loading";
import { AdminPage } from "@/components/admin/admin-page";
import { PageHeader } from "@/components/admin/page-header";
import { ProductCreate } from "@/components/admin/products/product-create";
import { loadResult } from "@/lib/admin/load";
import { fetchBrands, fetchCategories } from "@/lib/admin/server";

export const metadata: Metadata = { title: "New product · Admin" };

async function NewProductData() {
  const [categories, brands] = await Promise.all([
    loadResult(fetchCategories),
    loadResult(fetchBrands),
  ]);
  return <ProductCreate categories={categories} brands={brands} />;
}

export default function AdminNewProductPage() {
  return (
    <Suspense fallback={<AdminLoading />}>
      <AdminPage permission="catalog.write">
        <PageHeader title="New product">
          Creates a draft. Activate it once it has an image and all required
          specifications.
        </PageHeader>
        <NewProductData />
      </AdminPage>
    </Suspense>
  );
}
