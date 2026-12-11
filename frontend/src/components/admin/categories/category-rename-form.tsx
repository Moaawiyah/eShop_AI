"use client";

import { useState, type FormEvent } from "react";

import { FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { catalogApi } from "@/lib/admin/api";
import { validateCategoryFields } from "@/lib/admin/category-fields";
import type { AdminCategory } from "@/lib/api/models";

import type { CategoryAction } from "./use-category-action";

/** Renames and re-slugs the selected category (sends the `updated_at` it was read with). */
export function CategoryRenameForm({
  category,
  action,
}: {
  category: AdminCategory;
  action: CategoryAction;
}) {
  const [name, setName] = useState(category.name);
  const [slug, setSlug] = useState(category.slug);
  const [errors, setErrors] = useState<Record<string, string>>({});

  function submit(event: FormEvent): void {
    event.preventDefault();
    const found = validateCategoryFields({ name, slug });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    void action.run(
      () =>
        catalogApi.updateCategory(category.id, {
          updated_at: category.updated_at,
          name: name.trim(),
          slug: slug.trim(),
        }),
      "Category saved.",
    );
  }

  return (
    <form
      noValidate
      aria-label="Rename category"
      onSubmit={submit}
      className="grid gap-4 sm:grid-cols-2"
    >
      <FormField
        name="category-name"
        label="Name"
        autoComplete="off"
        value={name}
        error={errors.name}
        onChange={(event) => setName(event.target.value)}
      />
      <FormField
        name="category-slug"
        label="Slug"
        autoComplete="off"
        value={slug}
        error={errors.slug}
        onChange={(event) => setSlug(event.target.value)}
      />
      <div>
        <Button type="submit" size="lg" disabled={action.pending}>
          Save name and slug
        </Button>
      </div>
    </form>
  );
}
