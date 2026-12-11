import type { AdjustmentReason } from "@/lib/api/models";

export const ADJUSTMENT_REASONS: readonly {
  value: AdjustmentReason;
  label: string;
  hint: string;
}[] = [
  { value: "received", label: "Received", hint: "adds stock" },
  { value: "returned", label: "Returned", hint: "adds stock" },
  { value: "damaged", label: "Damaged", hint: "removes stock" },
  { value: "lost", label: "Lost", hint: "removes stock" },
  { value: "correction", label: "Correction", hint: "adds or removes stock" },
];

export const MAX_DELTA = 100_000;
export const MAX_THRESHOLD = 10_000;

const SIGN: Readonly<Record<AdjustmentReason, "+" | "-" | "either">> = {
  received: "+",
  returned: "+",
  damaged: "-",
  lost: "-",
  correction: "either",
};

export type AdjustmentCheck =
  | { ok: true; delta: number; reason: AdjustmentReason; resulting: number }
  | { ok: false; error: string | null; resulting: number | null };

/**
 * Client-side checks for the adjust form. UX only: the backend validates
 * again and stays authoritative. `error` is null while the form is merely
 * incomplete (nothing to complain about yet).
 */
export function checkAdjustment(
  deltaText: string,
  reason: string,
  onHand: number,
): AdjustmentCheck {
  const text = deltaText.trim();
  if (text === "") return { ok: false, error: null, resulting: null };
  if (!/^[+-]?\d+$/.test(text)) {
    return { ok: false, error: "Enter a whole number.", resulting: null };
  }
  const delta = Number(text);
  if (delta === 0) {
    return { ok: false, error: "The change cannot be zero.", resulting: null };
  }
  if (Math.abs(delta) > MAX_DELTA) {
    return {
      ok: false,
      error: `The change must be within ±${MAX_DELTA.toLocaleString("en-US")}.`,
      resulting: null,
    };
  }
  const resulting = onHand + delta;
  const known = ADJUSTMENT_REASONS.find((item) => item.value === reason);
  if (!known) return { ok: false, error: null, resulting };
  const sign = SIGN[known.value];
  if (sign === "+" && delta < 0) {
    return {
      ok: false,
      error: `${known.label} must be a positive number.`,
      resulting,
    };
  }
  if (sign === "-" && delta > 0) {
    return {
      ok: false,
      error: `${known.label} must be a negative number.`,
      resulting,
    };
  }
  if (resulting < 0) {
    return {
      ok: false,
      error: "That would take stock below zero.",
      resulting,
    };
  }
  return { ok: true, delta, reason: known.value, resulting };
}

/** Whole number 0..MAX_THRESHOLD, else null. */
export function parseThreshold(text: string): number | null {
  if (!/^\d{1,5}$/.test(text.trim())) return null;
  const value = Number(text);
  return value <= MAX_THRESHOLD ? value : null;
}
