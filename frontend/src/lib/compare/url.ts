import type { ProductDetail } from "@/lib/api/models";
import { isValidSlug } from "@/lib/catalog/slug";

import { MAX_COMPARE, topLevelOf } from "./rules";

export type ParsedCompare =
  { ok: true; slugs: string[] } | { ok: false; message: string };

/** Parses `?products=a,b,c` (untrusted): trims, dedupes, validates and caps. */
export function parseCompareParam(
  raw: string | string[] | undefined,
): ParsedCompare {
  const text = Array.isArray(raw) ? raw.join(",") : (raw ?? "");
  const slugs = [
    ...new Set(
      text
        .split(",")
        .map((part) => part.trim())
        .filter((part) => part !== ""),
    ),
  ];
  if (slugs.some((slug) => !isValidSlug(slug))) {
    return {
      ok: false,
      message: "The comparison link contains an invalid product.",
    };
  }
  if (slugs.length > MAX_COMPARE) {
    return {
      ok: false,
      message: `A comparison holds at most ${MAX_COMPARE} products, but this link lists ${slugs.length}.`,
    };
  }
  return { ok: true, slugs };
}

export function compareHref(slugs: readonly string[]): string {
  return slugs.length === 0
    ? "/compare"
    : `/compare?products=${slugs.map(encodeURIComponent).join(",")}`;
}

/** Checks that loaded products share one top-level category. */
export function checkSameTopLevel(
  products: readonly ProductDetail[],
): { ok: true } | { ok: false; message: string } {
  const tops = new Map(
    products.map((p) => [topLevelOf(p.category_path)?.slug ?? "", p]),
  );
  if (tops.size <= 1) return { ok: true };
  return {
    ok: false,
    message:
      "These products are in different top-level categories, so they cannot be compared. Choose products from one category.",
  };
}
