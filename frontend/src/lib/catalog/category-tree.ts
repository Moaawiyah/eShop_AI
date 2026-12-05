import type { CategoryNode, CategoryRef } from "@/lib/api/models";

/** Maps every category slug in the tree to its top-level category. */
export function topLevelMap(
  tree: readonly CategoryNode[],
): Record<string, CategoryRef> {
  const map: Record<string, CategoryRef> = {};
  const visit = (node: CategoryNode, top: CategoryRef) => {
    map[node.slug] = top;
    node.children.forEach((child) => visit(child, top));
  };
  for (const root of tree) visit(root, { slug: root.slug, name: root.name });
  return map;
}
