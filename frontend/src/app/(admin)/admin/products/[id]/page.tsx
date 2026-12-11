import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AdminLoading } from "@/components/admin/admin-loading";
import { AdminPage } from "@/components/admin/admin-page";
import { LoadError } from "@/components/admin/load-error";
import { PageHeader } from "@/components/admin/page-header";
import { ProductEditor } from "@/components/admin/products/product-editor";
import { loadAdminAccess } from "@/lib/admin/access";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import { fetchBrands, fetchCategories, fetchProduct } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Product · Admin" };

type Params = Promise<{ id: string }>;

async function ProductData({ id }: { id: number }) {
  const [access, product, categories, brands] = await Promise.all([
    loadAdminAccess(),
    loadResult(() => fetchProduct(id)),
    loadResult(fetchCategories),
    loadResult(fetchBrands),
  ]);
  if (!product.ok && product.code === "product_not_found") notFound();
  if (!product.ok || !categories.ok) {
    const failed = product.ok ? categories : product;
    if (failed.ok) return null;
    return (
      <LoadError
        message={failed.message}
        correlationId={failed.correlationId}
      />
    );
  }
  return (
    <>
      <PageHeader title={product.data.name}>SKU {product.data.sku}</PageHeader>
      <ProductEditor
        initial={product.data}
        categories={categories.data.items}
        brands={brands.ok ? brands.data : []}
        canWrite={hasPermission(access.permissions, "catalog.write")}
      />
    </>
  );
}

async function ProductContent({ params }: { params: Params }) {
  const raw = (await params).id;
  const id = /^\d{1,9}$/.test(raw) ? Number(raw) : 0;
  if (id < 1) notFound();
  return (
    <AdminPage permission="catalog.read">
      <ProductData id={id} />
    </AdminPage>
  );
}

export default function AdminProductPage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<AdminLoading />}>
      <ProductContent params={params} />
    </Suspense>
  );
}
