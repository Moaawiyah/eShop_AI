/** Shared parsing of untrusted URL parameters for the admin list pages. */
export type RawParams = Record<string, string | string[] | undefined>;

const MAX_TEXT = 100;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MS = 86_400_000;

export function first(
  raw: string | string[] | undefined,
  max = MAX_TEXT,
): string | undefined {
  const value = typeof raw === "string" ? raw : raw?.[0];
  const trimmed = value?.trim().slice(0, max);
  return trimmed ? trimmed : undefined;
}

/** `YYYY-MM-DD` that is a real calendar day, else undefined. */
export function validDay(value: string | undefined): string | undefined {
  if (value === undefined || !DAY.test(value)) return undefined;
  const time = Date.parse(`${value}T00:00:00Z`);
  return Number.isNaN(time) ||
    new Date(time).toISOString().slice(0, 10) !== value
    ? undefined
    : value;
}

export function positiveInt(value: string | undefined): number | undefined {
  if (value === undefined || !/^\d{1,9}$/.test(value)) return undefined;
  const number = Number(value);
  return number >= 1 ? number : undefined;
}

/** The value when it is one of `allowed`, else undefined. */
export function oneOf<T extends string>(
  value: string | undefined,
  allowed: readonly T[],
): T | undefined {
  return allowed.find((item) => item === value);
}

export function dayStart(day: string): string {
  return `${day}T00:00:00Z`;
}

/** Start of the day after `day` (the API's exclusive upper bound). */
export function nextDayStart(day: string): string {
  return dayStart(
    new Date(Date.parse(dayStart(day)) + DAY_MS).toISOString().slice(0, 10),
  );
}

/** Query string (no `?`); undefined and empty values are omitted. */
export function serializeParams(
  entries: readonly [string, string | number | undefined][],
): string {
  const search = new URLSearchParams();
  for (const [key, value] of entries) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  return search.toString();
}

export function pageEntry(page: number): [string, number | undefined] {
  return ["page", page > 1 ? page : undefined];
}
