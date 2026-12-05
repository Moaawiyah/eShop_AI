import { MAX_COMPARE, type CompareItem } from "./rules";

export const STORAGE_KEY = "eshop.compare.v1";

function isItem(value: unknown): value is CompareItem {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  return (
    typeof item.slug === "string" &&
    typeof item.name === "string" &&
    typeof item.topSlug === "string" &&
    typeof item.topName === "string"
  );
}

/** Parses stored text (untrusted): invalid, mixed or oversized data is dropped. */
export function parseStoredItems(text: string | null): CompareItem[] {
  if (!text) return [];
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return [];
  }
  if (!Array.isArray(data)) return [];
  const items = data.filter(isItem).slice(0, MAX_COMPARE);
  const top = items[0]?.topSlug;
  return items.filter((item) => item.topSlug === top);
}
