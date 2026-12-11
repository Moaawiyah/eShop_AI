"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { SelectInput } from "@/components/admin/select-input";
import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { categoryOptions } from "@/lib/admin/catalog-tree";
import type { AdminBrand, AdminCategory, AdminProduct } from "@/lib/api/models";

import { ImageFields } from "./image-fields";
import { SpecFields } from "./spec-fields";
import { useProductForm } from "./use-product-form";

type ProductFormProps = {
  /** `null` creates a draft. */
  product: AdminProduct | null;
  categories: readonly AdminCategory[];
  brands: readonly AdminBrand[];
  readOnly?: boolean;
  onSaved: (product: AdminProduct) => void;
  /** Offered after a `stale_record` conflict. */
  onReload?: () => void;
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-4 rounded-2xl border bg-card p-5">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/** Create (draft) or edit form; money is typed in dollars and sent as cents. */
export function ProductForm({
  product,
  categories,
  brands,
  readOnly = false,
  onSaved,
  onReload,
}: ProductFormProps) {
  const form = useProductForm({ product, categories, onSaved });
  const { values, errors } = form;
  const ref = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (!form.failure) return;
    (
      ref.current?.querySelector<HTMLElement>('[aria-invalid="true"]') ??
      ref.current?.querySelector<HTMLElement>("[data-error-summary]")
    )?.focus();
  }, [form.failure, errors]);

  const text = (name: "sku" | "slug" | "name" | "brand", label: string) => (
    <FormField
      name={name}
      label={label}
      autoComplete="off"
      value={values[name]}
      error={errors[name]}
      disabled={readOnly || (name === "sku" && product !== null)}
      list={name === "brand" ? "brand-options" : undefined}
      onChange={(event) => form.set({ [name]: event.target.value })}
    />
  );

  return (
    <form
      ref={ref}
      noValidate
      aria-label={product ? "Edit product" : "New product"}
      onSubmit={(event) => void form.submit(event)}
      className="space-y-6"
    >
      <Section title="Details">
        <div className="grid gap-4 sm:grid-cols-2">
          {text("sku", "SKU")}
          {text("slug", "Slug")}
          {text("name", "Name")}
          {text("brand", "Brand")}
          <datalist id="brand-options">
            {brands.map((brand) => (
              <option key={brand.slug} value={brand.name} />
            ))}
          </datalist>
          <SelectInput
            id="field-categoryId"
            label="Category"
            value={values.categoryId}
            placeholder="Choose a category"
            options={categoryOptions(categories)}
            error={errors.categoryId}
            disabled={readOnly}
            onChange={(categoryId) => form.set({ categoryId })}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="field-description" className="text-sm font-medium">
            Description
          </label>
          <textarea
            id="field-description"
            rows={4}
            value={values.description}
            disabled={readOnly}
            onChange={(event) => form.set({ description: event.target.value })}
            className="w-full rounded-lg border border-input bg-transparent px-2.5 py-2 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm dark:bg-input/30"
          />
        </div>
      </Section>
      <Section title="Pricing (USD)">
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField
            name="price"
            label="Price"
            autoComplete="off"
            inputMode="decimal"
            value={values.price}
            error={errors.price}
            hint="In dollars, e.g. 19.99."
            disabled={readOnly}
            onChange={(event) => form.set({ price: event.target.value })}
          />
          <FormField
            name="listPrice"
            label="List price (optional)"
            autoComplete="off"
            inputMode="decimal"
            value={values.listPrice}
            error={errors.listPrice}
            disabled={readOnly}
            onChange={(event) => form.set({ listPrice: event.target.value })}
          />
        </div>
      </Section>
      <Section title="Specifications">
        <SpecFields
          attributes={form.attributes}
          values={values.specs}
          errors={errors}
          disabled={readOnly}
          onChange={form.setSpec}
        />
      </Section>
      <Section title="Images">
        <ImageFields
          images={values.images}
          errors={errors}
          disabled={readOnly}
          onChange={(images) => form.set({ images })}
        />
      </Section>
      <ErrorSummary message={form.failure} />
      {form.stale && onReload ? (
        <Button type="button" variant="outline" size="lg" onClick={onReload}>
          Reload the latest version
        </Button>
      ) : null}
      {readOnly ? null : (
        <Button type="submit" size="lg" disabled={form.pending}>
          {form.pending
            ? "Saving…"
            : product
              ? "Save changes"
              : "Create draft product"}
        </Button>
      )}
    </form>
  );
}
