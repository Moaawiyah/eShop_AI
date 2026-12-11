"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { catalogApi } from "@/lib/admin/api";
import {
  addAttribute,
  MAX_ATTRIBUTES,
  moveAttribute,
  removeAttribute,
  toDrafts,
  toPayload,
  updateAttribute,
  validateAttributes,
} from "@/lib/admin/attribute-editor";
import type { AdminCategory } from "@/lib/api/models";

import { AttributeRow } from "./attribute-row";
import type { CategoryAction } from "./use-category-action";

/**
 * Edits the category's own attribute schema. Saving sends the whole list (a
 * full replacement) with the `updated_at` it was read with.
 */
export function AttributeEditor({
  category,
  action,
}: {
  category: AdminCategory;
  action: CategoryAction;
}) {
  const [drafts, setDrafts] = useState(() => toDrafts(category.attributes));
  const [errors, setErrors] = useState<Record<string, string>>({});

  function save(): void {
    const found = validateAttributes(drafts);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    void action.run(
      () =>
        catalogApi.setAttributes(category.id, {
          updated_at: category.updated_at,
          attributes: toPayload(drafts),
        }),
      "Attribute schema saved.",
    );
  }

  return (
    <div className="space-y-4">
      {drafts.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          This category defines no attributes of its own.
        </p>
      ) : null}
      {drafts.map((attribute, index) => (
        <AttributeRow
          key={index}
          index={index}
          count={drafts.length}
          attribute={attribute}
          errors={errors}
          onChange={(patch) =>
            setDrafts((list) => updateAttribute(list, index, patch))
          }
          onMove={(delta) =>
            setDrafts((list) => moveAttribute(list, index, delta))
          }
          onRemove={() => setDrafts((list) => removeAttribute(list, index))}
        />
      ))}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="lg"
          disabled={drafts.length >= MAX_ATTRIBUTES}
          onClick={() => setDrafts(addAttribute)}
        >
          Add attribute
        </Button>
        <Button
          type="button"
          size="lg"
          disabled={action.pending}
          onClick={save}
        >
          Save attribute schema
        </Button>
      </div>
    </div>
  );
}
