"use client";

import { useState, type FormEvent } from "react";

import { SelectInput } from "@/components/admin/select-input";
import { FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { catalogApi } from "@/lib/admin/api";
import { categoryOptions } from "@/lib/admin/catalog-tree";
import { validateCategoryFields } from "@/lib/admin/category-fields";
import type { AdminCategory } from "@/lib/api/models";

import type { CategoryAction } from "./use-category-action";

/** Creates a root category (no parent) or a child of the chosen parent. */
export function CategoryCreateForm({
  items,
  action,
}: {
  items: readonly AdminCategory[];
  action: CategoryAction;
}) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [parent, setParent] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  async function submit(event: FormEvent): Promise<void> {
    event.preventDefault();
    const found = validateCategoryFields({ name, slug });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const created = await action.run(
      () =>
        catalogApi.createCategory({
          name: name.trim(),
          slug: slug.trim(),
          parent_id: parent === "" ? null : Number(parent),
        }),
      "Category created.",
    );
    if (created) {
      setName("");
      setSlug("");
    }
  }

  return (
    <form
      noValidate
      aria-label="New category"
      onSubmit={(event) => void submit(event)}
      className="space-y-4 rounded-2xl border bg-card p-5"
    >
      <h2 className="text-lg font-semibold">New category</h2>
      <FormField
        name="new-category-name"
        label="Name"
        autoComplete="off"
        value={name}
        error={errors.name}
        onChange={(event) => setName(event.target.value)}
      />
      <FormField
        name="new-category-slug"
        label="Slug"
        autoComplete="off"
        value={slug}
        error={errors.slug}
        onChange={(event) => setSlug(event.target.value)}
      />
      <SelectInput
        id="new-category-parent"
        label="Parent"
        value={parent}
        placeholder="Top level"
        options={categoryOptions(items)}
        onChange={setParent}
      />
      <Button type="submit" size="lg" disabled={action.pending}>
        Create category
      </Button>
    </form>
  );
}
