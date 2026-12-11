import type { AnalyticsPreset } from "@/lib/api/models";

export const ANALYTICS_PRESETS: readonly {
  value: AnalyticsPreset;
  label: string;
}[] = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
  { value: "365d", label: "365 days" },
];

export const DEFAULT_ANALYTICS_PRESET: AnalyticsPreset = "30d";

/** Either a preset or a custom UTC day range; `compare` adds the previous period. */
export type AnalyticsQuery =
  | { kind: "preset"; period: AnalyticsPreset; compare: boolean }
  | { kind: "custom"; from: string; to: string; compare: boolean };

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
type Raw = Record<string, string | string[] | undefined>;

const first = (raw: string | string[] | undefined): string | undefined =>
  typeof raw === "string" ? raw : raw?.[0];

function isDay(value: string | undefined): value is string {
  return (
    value !== undefined &&
    ISO_DAY.test(value) &&
    !Number.isNaN(Date.parse(`${value}T00:00:00Z`))
  );
}

/**
 * The URL parameters, limited to the allow-list. A custom range needs both valid days
 * (order and span are validated by the API); anything else falls back to the default preset.
 */
export function parseAnalyticsQuery(raw: Raw): AnalyticsQuery {
  const compare = first(raw.compare) === "1";
  const from = first(raw.from);
  const to = first(raw.to);
  if (isDay(from) && isDay(to)) return { kind: "custom", from, to, compare };
  const period =
    ANALYTICS_PRESETS.find((p) => p.value === first(raw.period))?.value ??
    DEFAULT_ANALYTICS_PRESET;
  return { kind: "preset", period, compare };
}

/** The `/admin/analytics` URL for a query; defaults are omitted. */
export function analyticsHref(query: AnalyticsQuery): string {
  const search = new URLSearchParams();
  if (query.kind === "custom") {
    search.set("from", query.from);
    search.set("to", query.to);
  } else if (query.period !== DEFAULT_ANALYTICS_PRESET) {
    search.set("period", query.period);
  }
  if (query.compare) search.set("compare", "1");
  const text = search.toString();
  return text ? `/admin/analytics?${text}` : "/admin/analytics";
}

export function toAnalyticsApiQuery(query: AnalyticsQuery) {
  const range =
    query.kind === "custom"
      ? { from: query.from, to: query.to }
      : { period: query.period };
  return { ...range, ...(query.compare ? { compare: true } : {}) };
}
