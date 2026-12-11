import type { AdminAttribute, AttributeInput } from "@/lib/api/models";

/** An attribute while editing (the unit is text; empty means none). */
export type AttributeDraft = Omit<AdminAttribute, "unit"> & { unit: string };

export const MAX_ATTRIBUTES = 40;
const KEY = /^[a-z][a-z0-9_]{0,39}$/;

export function blankAttribute(): AttributeDraft {
  return {
    key: "",
    name: "",
    data_type: "text",
    unit: "",
    filterable: false,
    comparable: false,
    required: false,
  };
}

export function toDrafts(
  attributes: readonly AdminAttribute[],
): AttributeDraft[] {
  return attributes.map((a) => ({ ...a, unit: a.unit ?? "" }));
}

export function addAttribute(list: readonly AttributeDraft[]) {
  return list.length >= MAX_ATTRIBUTES
    ? [...list]
    : [...list, blankAttribute()];
}

export function removeAttribute(
  list: readonly AttributeDraft[],
  index: number,
) {
  return list.filter((_, i) => i !== index);
}

export function updateAttribute(
  list: readonly AttributeDraft[],
  index: number,
  patch: Partial<AttributeDraft>,
): AttributeDraft[] {
  return list.map((item, i) => (i === index ? { ...item, ...patch } : item));
}

/** Moves an item up (-1) or down (+1); out-of-range moves change nothing. */
export function moveAttribute(
  list: readonly AttributeDraft[],
  index: number,
  delta: -1 | 1,
): AttributeDraft[] {
  const target = index + delta;
  const next = [...list];
  const item = next[index];
  if (item === undefined || target < 0 || target >= next.length) return next;
  next.splice(index, 1);
  next.splice(target, 0, item);
  return next;
}

/** Errors by `<index>.<field>`; an empty object means the list is valid. */
export function validateAttributes(
  list: readonly AttributeDraft[],
): Record<string, string> {
  const errors: Record<string, string> = {};
  const seen = new Set<string>();
  list.forEach((item, index) => {
    const key = item.key.trim();
    if (!KEY.test(key)) {
      errors[`${index}.key`] =
        "Start with a letter; use lowercase letters, digits or underscores (max 40).";
    } else if (seen.has(key)) {
      errors[`${index}.key`] = "Keys must be unique.";
    }
    seen.add(key);
    if (item.name.trim() === "") errors[`${index}.name`] = "Required.";
    if (item.unit.trim().length > 20)
      errors[`${index}.unit`] = "Max 20 characters.";
  });
  return errors;
}

/** The full replacement list, in display order. */
export function toPayload(list: readonly AttributeDraft[]): AttributeInput[] {
  return list.map((item) => ({
    key: item.key.trim(),
    name: item.name.trim(),
    data_type: item.data_type,
    unit: item.unit.trim() === "" ? null : item.unit.trim(),
    filterable: item.filterable,
    comparable: item.comparable,
    required: item.required,
  }));
}
