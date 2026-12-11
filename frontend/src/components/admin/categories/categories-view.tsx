"use client";

import { useState } from "react";

import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { findCategory } from "@/lib/admin/catalog-tree";
import type { Loaded } from "@/lib/admin/load";
import type { AdminCategoryTree } from "@/lib/api/models";

import { CategoryCreateForm } from "./category-create-form";
import { CategoryPanel } from "./category-panel";
import { CategoryTree } from "./category-tree";
import { useCategoryAction } from "./use-category-action";

/**
 * Tree, selected-category panel and create form. The tree comes from the
 * server and is refreshed after every write, so each write carries the
 * `updated_at` of the latest read.
 */
export function CategoriesView({
  tree,
  canWrite,
}: {
  tree: Loaded<AdminCategoryTree>;
  canWrite: boolean;
}) {
  const action = useCategoryAction();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  if (!tree.ok) {
    return (
      <LoadError message={tree.message} correlationId={tree.correlationId} />
    );
  }
  const items = tree.data.items;
  const selected = selectedId === null ? null : findCategory(items, selectedId);
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
      <div className="space-y-6">
        <nav aria-label="Categories" className="rounded-2xl border bg-card p-3">
          {items.length === 0 ? (
            <EmptyTable
              title="No categories yet"
              hint="Create a top-level category to begin."
            />
          ) : (
            <CategoryTree
              items={items}
              selectedId={selected?.id ?? null}
              onSelect={(id) => {
                action.clear();
                setSelectedId(id);
              }}
            />
          )}
        </nav>
        {canWrite ? <CategoryCreateForm items={items} action={action} /> : null}
      </div>
      {selected ? (
        <CategoryPanel
          key={`${selected.id}-${selected.updated_at}`}
          items={items}
          category={selected}
          canWrite={canWrite}
          action={action}
        />
      ) : (
        <p className="rounded-2xl border border-dashed bg-card p-8 text-center text-sm text-muted-foreground">
          Select a category to see its details.
        </p>
      )}
    </div>
  );
}
