import Link from "next/link";

import { FilterForm } from "@/components/admin/filter-form";
import {
  ANALYTICS_PRESETS,
  analyticsHref,
  type AnalyticsQuery,
} from "@/lib/admin/analytics-query";
import { cn } from "@/lib/utils";

const LINK =
  "block rounded-lg px-3 py-1.5 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring";

/**
 * Date range kept in the URL: preset links (work without script), a custom UTC day range
 * (`from` and `to`, validated by the API) and a switch for the previous-period comparison.
 */
export function RangeSelector({ query }: { query: AnalyticsQuery }) {
  const compare = query.compare;
  return (
    <div className="mb-6 space-y-4">
      <nav aria-label="Reporting range" className="flex flex-wrap gap-3">
        <ul className="inline-flex flex-wrap gap-1 rounded-xl border bg-card p-1">
          {ANALYTICS_PRESETS.map(({ value, label }) => {
            const current = query.kind === "preset" && query.period === value;
            return (
              <li key={value}>
                <Link
                  href={analyticsHref({
                    kind: "preset",
                    period: value,
                    compare,
                  })}
                  aria-current={current ? "page" : undefined}
                  className={cn(
                    LINK,
                    current
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                  )}
                >
                  {label}
                </Link>
              </li>
            );
          })}
        </ul>
        <Link
          href={analyticsHref({ ...query, compare: !compare })}
          className={cn(
            LINK,
            "border",
            compare
              ? "border-primary bg-accent text-accent-foreground"
              : "text-muted-foreground hover:bg-accent",
          )}
        >
          {/* A link, so state is in its text (aria-pressed is only valid on buttons). */}
          {compare ? "Hide comparison" : "Compare with previous period"}
        </Link>
      </nav>
      <FilterForm
        label="Custom date range (UTC)"
        basePath="/admin/analytics"
        extra={compare ? { compare: "1" } : undefined}
        fields={[
          {
            name: "from",
            label: "From (UTC)",
            type: "date",
            value: query.kind === "custom" ? query.from : "",
          },
          {
            name: "to",
            label: "To (UTC)",
            type: "date",
            value: query.kind === "custom" ? query.to : "",
          },
        ]}
      />
    </div>
  );
}
