import type { CategoryRef } from "@/lib/api/models";

/** FR-CMP-001: up to four products from one top-level category. */
export const MAX_COMPARE = 4;

export type CompareItem = {
  slug: string;
  name: string;
  /** Top-level category: the first element of the product's category path. */
  topSlug: string;
  topName: string;
};

export type AddResult =
  { ok: true } | { ok: false; reason: "full" | "category"; message: string };

/** The top-level category of a `category_path` (null for an empty path). */
export function topLevelOf(path: readonly CategoryRef[]): CategoryRef | null {
  return path[0] ?? null;
}

/** Whether `candidate` may join `items`; the message is user-facing. */
export function canAdd(
  items: readonly CompareItem[],
  candidate: CompareItem,
): AddResult {
  if (items.some((item) => item.slug === candidate.slug)) return { ok: true };
  if (items.length >= MAX_COMPARE) {
    return {
      ok: false,
      reason: "full",
      message: `You can compare up to ${MAX_COMPARE} products. Remove one to add ${candidate.name}.`,
    };
  }
  const current = items[0];
  if (current && current.topSlug !== candidate.topSlug) {
    return {
      ok: false,
      reason: "category",
      message: `${candidate.name} is in ${candidate.topName}, but your comparison is for ${current.topName}. Only products from the same top-level category can be compared.`,
    };
  }
  return { ok: true };
}

/** The comparison entry for a product detail (needs its category path). */
export function toCompareItem(product: {
  slug: string;
  name: string;
  category: CategoryRef;
  category_path: readonly CategoryRef[];
}): CompareItem {
  const top = topLevelOf(product.category_path) ?? product.category;
  return {
    slug: product.slug,
    name: product.name,
    topSlug: top.slug,
    topName: top.name,
  };
}
