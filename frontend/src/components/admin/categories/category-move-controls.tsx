"use client";

import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";
import { useState } from "react";

import { SelectInput } from "@/components/admin/select-input";
import { Button } from "@/components/ui/button";
import { catalogApi } from "@/lib/admin/api";
import { moveTargets, siblingsOf } from "@/lib/admin/catalog-tree";
import type { AdminCategory } from "@/lib/api/models";

import type { CategoryAction } from "./use-category-action";

/** The API clamps `position` (max 1000), so this appends to the new parent. */
const LAST_POSITION = 1000;

type Props = {
  items: readonly AdminCategory[];
  category: AdminCategory;
  action: CategoryAction;
};

/** Reorder among siblings (up/down) and move to another parent. */
export function CategoryMoveControls({ items, category, action }: Props) {
  const currentParent =
    category.parent_id === null ? "" : String(category.parent_id);
  const [parent, setParent] = useState(currentParent);
  const siblings = siblingsOf(items, category);
  const index = siblings.findIndex((node) => node.id === category.id);
  const options = moveTargets(items, category).map((node) => ({
    value: String(node.id),
    label: `${"— ".repeat(node.depth)}${node.name}`,
  }));

  const move = (parentId: number | null, position: number, done: string) =>
    action.run(
      () =>
        catalogApi.moveCategory(category.id, {
          updated_at: category.updated_at,
          parent_id: parentId,
          position,
        }),
      done,
    );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          disabled={action.pending || index <= 0}
          onClick={() => void move(category.parent_id, index - 1, "Moved up.")}
        >
          <ArrowUpIcon aria-hidden="true" /> Move up
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={action.pending || index < 0 || index >= siblings.length - 1}
          onClick={() =>
            void move(category.parent_id, index + 1, "Moved down.")
          }
        >
          <ArrowDownIcon aria-hidden="true" /> Move down
        </Button>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-48 flex-1">
          <SelectInput
            id="move-parent"
            label="Move to parent"
            value={parent}
            placeholder="Top level"
            options={options}
            onChange={setParent}
          />
        </div>
        <Button
          type="button"
          size="lg"
          className="h-10"
          disabled={action.pending || parent === currentParent}
          onClick={() =>
            void move(
              parent === "" ? null : Number(parent),
              LAST_POSITION,
              "Category moved.",
            )
          }
        >
          Move
        </Button>
      </div>
    </div>
  );
}
