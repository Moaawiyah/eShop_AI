"use client";

import { useRouter } from "next/navigation";

import { LoadError } from "@/components/admin/load-error";
import type { Loaded } from "@/lib/admin/load";
import type { AdminBrand, AdminCategoryTree } from "@/lib/api/models";

import { ProductForm } from "./product-form";

/** New draft product; on success the editor for it opens. */
export function ProductCreate({
  categories,
  brands,
}: {
  categories: Loaded<AdminCategoryTree>;
  brands: Loaded<AdminBrand[]>;
}) {
  const router = useRouter();
  if (!categories.ok) {
    return (
      <LoadError
        message={categories.message}
        correlationId={categories.correlationId}
      />
    );
  }
  return (
    <ProductForm
      product={null}
      categories={categories.data.items}
      brands={brands.ok ? brands.data : []}
      onSaved={(created) => router.push(`/admin/products/${created.id}`)}
    />
  );
}
