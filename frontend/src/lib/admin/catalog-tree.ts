import type { AdminAttribute, AdminCategory } from "@/lib/api/models";

/** Pre-order list of every category in the tree. */
export function flattenTree(items: readonly AdminCategory[]): AdminCategory[] {
  return items.flatMap((node) => [node, ...flattenTree(node.children)]);
}

export function findCategory(
  items: readonly AdminCategory[],
  id: number,
): AdminCategory | null {
  return flattenTree(items).find((node) => node.id === id) ?? null;
}

/** Ids of a category's descendants (not the category itself). */
export function descendantIds(category: AdminCategory): Set<number> {
  return new Set(flattenTree(category.children).map((node) => node.id));
}

/** Ancestors from the top level down to the direct parent. */
export function ancestorsOf(
  items: readonly AdminCategory[],
  id: number,
): AdminCategory[] {
  const byId = new Map(flattenTree(items).map((node) => [node.id, node]));
  const chain: AdminCategory[] = [];
  let parentId = byId.get(id)?.parent_id ?? null;
  while (parentId !== null) {
    const parent = byId.get(parentId);
    if (!parent) break;
    chain.unshift(parent);
    parentId = parent.parent_id;
  }
  return chain;
}

export type EffectiveAttribute = AdminAttribute & {
  /** Name of the ancestor that defines it; null for the category's own. */
  inheritedFrom: string | null;
};

/**
 * The attributes a product in the category is validated against: ancestors'
 * first, then the category's own (the backend checks the same set).
 */
export function effectiveAttributes(
  items: readonly AdminCategory[],
  categoryId: number,
): EffectiveAttribute[] {
  const own = findCategory(items, categoryId);
  if (!own) return [];
  return [...ancestorsOf(items, categoryId), own].flatMap((node) =>
    node.attributes.map((attribute) => ({
      ...attribute,
      inheritedFrom: node.id === categoryId ? null : node.name,
    })),
  );
}

/**
 * Parents a category may move to: not itself, not its descendants (a cycle)
 * and not archived. `null` (the top level) is added by the caller.
 */
export function moveTargets(
  items: readonly AdminCategory[],
  category: AdminCategory,
): AdminCategory[] {
  const excluded = descendantIds(category);
  excluded.add(category.id);
  return flattenTree(items).filter(
    (node) => !excluded.has(node.id) && !node.archived,
  );
}

/** Siblings (in display order) of a category, including itself. */
export function siblingsOf(
  items: readonly AdminCategory[],
  category: AdminCategory,
): readonly AdminCategory[] {
  if (category.parent_id === null) return items;
  return findCategory(items, category.parent_id)?.children ?? [];
}

/** Product category choices: non-archived, labelled with their path. */
export function categoryOptions(
  items: readonly AdminCategory[],
): { value: string; label: string }[] {
  return flattenTree(items)
    .filter((node) => !node.archived)
    .map((node) => ({
      value: String(node.id),
      label: `${"— ".repeat(node.depth)}${node.name}`,
    }));
}
