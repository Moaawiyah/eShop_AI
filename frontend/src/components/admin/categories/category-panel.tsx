"use client";

import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { catalogApi } from "@/lib/admin/api";
import type { AdminCategory } from "@/lib/api/models";

import { AttributeEditor } from "./attribute-editor";
import { CategoryMoveControls } from "./category-move-controls";
import { CategoryRenameForm } from "./category-rename-form";
import { ActionFeedback, type CategoryAction } from "./use-category-action";

type CategoryPanelProps = {
  items: readonly AdminCategory[];
  category: AdminCategory;
  canWrite: boolean;
  action: CategoryAction;
};

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3 border-t pt-5 first:border-t-0 first:pt-0">
      <h3 className="font-semibold">{title}</h3>
      {children}
    </section>
  );
}

/** Details and write controls of the selected category. */
export function CategoryPanel({
  items,
  category,
  canWrite,
  action,
}: CategoryPanelProps) {
  const version = { updated_at: category.updated_at };
  return (
    <section
      aria-labelledby="category-heading"
      className="space-y-5 rounded-2xl border bg-card p-5"
    >
      <header className="flex flex-wrap items-center gap-2">
        <h2 id="category-heading" className="text-lg font-semibold">
          {category.name}
        </h2>
        {category.archived ? <Badge variant="muted">Archived</Badge> : null}
        <span className="font-mono text-xs text-muted-foreground">
          {category.slug}
        </span>
      </header>
      <ActionFeedback action={action} />
      {canWrite ? (
        <>
          <Block title="Name and slug">
            <CategoryRenameForm category={category} action={action} />
          </Block>
          <Block title="Position">
            <CategoryMoveControls
              items={items}
              category={category}
              action={action}
            />
          </Block>
          <Block title={category.archived ? "Restore" : "Archive"}>
            <Button
              type="button"
              size="lg"
              variant={category.archived ? "outline" : "destructive"}
              disabled={action.pending}
              onClick={() =>
                void action.run(
                  () =>
                    category.archived
                      ? catalogApi.restoreCategory(category.id, version)
                      : catalogApi.archiveCategory(category.id, version),
                  category.archived
                    ? "Category restored."
                    : "Category archived.",
                )
              }
            >
              {category.archived ? "Restore category" : "Archive category"}
            </Button>
          </Block>
        </>
      ) : null}
      <Block title="Attributes">
        {canWrite ? (
          <AttributeEditor category={category} action={action} />
        ) : (
          <ul className="list-disc pl-5 text-sm">
            {category.attributes.map((a) => (
              <li key={a.key}>
                {a.name} ({a.data_type}
                {a.unit ? `, ${a.unit}` : ""})
              </li>
            ))}
          </ul>
        )}
      </Block>
    </section>
  );
}
