"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { FormEvent } from "react";

import { SelectField } from "@/components/forms/choice-fields";
import { FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import {
  parseProductQuery,
  productListHref,
  type ProductQuery,
} from "@/lib/admin/product-query";

type Option = { value: string; label: string };

const STATUS_OPTIONS: Option[] = [
  { value: "draft", label: "Draft" },
  { value: "active", label: "Active" },
  { value: "archived", label: "Archived" },
];

/**
 * Filters live in the URL (`/admin/products?status=draft`): submitting
 * navigates, so a reload or shared link keeps the state. Values pass through
 * the same parser the page uses; the page resets to 1.
 */
export function ProductFilters({
  query,
  categories,
  brands,
}: {
  query: ProductQuery;
  categories: readonly Option[];
  brands: readonly Option[];
}) {
  const router = useRouter();

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const raw = Object.fromEntries(
      ["q", "status", "category_id", "brand"].map((name) => [
        name,
        String(data.get(name) ?? ""),
      ]),
    );
    router.push(productListHref(parseProductQuery(raw)));
  }

  return (
    <form
      onSubmit={submit}
      aria-label="Product filters"
      className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
    >
      <FormField
        name="q"
        label="Search"
        autoComplete="off"
        defaultValue={query.q ?? ""}
        placeholder="Name or SKU"
      />
      <SelectField
        name="status"
        label="Status"
        placeholder="All statuses"
        options={STATUS_OPTIONS}
        defaultValue={query.status ?? ""}
      />
      <SelectField
        name="category_id"
        label="Category"
        placeholder="All categories"
        options={categories}
        defaultValue={query.categoryId ? String(query.categoryId) : ""}
      />
      <SelectField
        name="brand"
        label="Brand"
        placeholder="All brands"
        options={brands}
        defaultValue={query.brand ?? ""}
      />
      <div className="flex items-end gap-2">
        <Button type="submit" size="lg" className="h-10">
          Apply filters
        </Button>
        <Button asChild variant="outline" size="lg" className="h-10">
          <Link href="/admin/products">Clear</Link>
        </Button>
      </div>
    </form>
  );
}
