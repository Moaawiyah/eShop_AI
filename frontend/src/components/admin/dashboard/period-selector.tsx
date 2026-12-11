import Link from "next/link";

import { PERIODS, periodHref } from "@/lib/admin/dashboard";
import type { DashboardPeriod } from "@/lib/api/models";
import { cn } from "@/lib/utils";

/** Period choice kept in the URL (`/admin?period=7d`); plain links, so it works without script. */
export function PeriodSelector({ period }: { period: DashboardPeriod }) {
  return (
    <nav aria-label="Reporting period" className="mb-6">
      <ul className="inline-flex flex-wrap gap-1 rounded-xl border bg-card p-1">
        {PERIODS.map(({ value, label }) => (
          <li key={value}>
            <Link
              href={periodHref(value)}
              aria-current={value === period ? "page" : undefined}
              className={cn(
                "block rounded-lg px-3 py-1.5 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
                value === period
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:bg-accent hover:text-accent-foreground",
              )}
            >
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
