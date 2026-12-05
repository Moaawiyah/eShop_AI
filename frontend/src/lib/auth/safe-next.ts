export const DEFAULT_AFTER_SIGN_IN = "/account";

const MAX_LENGTH = 2048;
// Controls, whitespace (browsers strip tabs and newlines, turning `/\t/x` into
// `//x`) and backslashes (treated as slashes by browsers).
const FORBIDDEN = /[\u0000- \u007f\\]/;
const AUTH_PAGES = /^\/(sign-in|register)(\/|\?|#|$)/;
const PROBE_ORIGIN = "http://same-origin.invalid";

/**
 * Validates the post-sign-in `next` parameter against open redirects: only
 * same-origin relative paths are returned; anything else gives `fallback`.
 */
export function safeNextPath(
  raw: string | readonly string[] | null | undefined,
  fallback: string = DEFAULT_AFTER_SIGN_IN,
): string {
  const value = typeof raw === "string" ? raw : raw?.[0];
  if (typeof value !== "string" || value === "") return fallback;
  if (value.length > MAX_LENGTH || FORBIDDEN.test(value)) return fallback;
  if (!value.startsWith("/") || value.startsWith("//")) return fallback;
  if (AUTH_PAGES.test(value)) return fallback; // would loop back to the form
  try {
    if (new URL(value, PROBE_ORIGIN).origin !== PROBE_ORIGIN) return fallback;
  } catch {
    return fallback;
  }
  return value;
}
