import type { DashboardPeriod } from "@/lib/api/models";

export const DEFAULT_PERIOD: DashboardPeriod = "30d";

export const PERIODS: readonly { value: DashboardPeriod; label: string }[] = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
  { value: "all", label: "All time" },
];

/** The `period` URL parameter, limited to the allow-list; anything else is the default. */
export function parsePeriod(
  raw: string | string[] | undefined,
): DashboardPeriod {
  const value = typeof raw === "string" ? raw : raw?.[0];
  return (
    PERIODS.find((period) => period.value === value)?.value ?? DEFAULT_PERIOD
  );
}

/** `/admin` for the default period, otherwise `/admin?period=...`. */
export function periodHref(period: DashboardPeriod): string {
  return period === DEFAULT_PERIOD ? "/admin" : `/admin?period=${period}`;
}
