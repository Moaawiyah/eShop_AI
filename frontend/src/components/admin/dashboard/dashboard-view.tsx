import { LoadError } from "@/components/admin/load-error";
import type { Loaded } from "@/lib/admin/load";
import type { Dashboard, DashboardPeriod, ImportList } from "@/lib/api/models";

import { LowStockList } from "./attention-cards";
import { KpiCards } from "./kpi-cards";
import { PeriodSelector } from "./period-selector";
import { RecentImportsCard } from "./recent-imports-card";
import { RevenueChartCard } from "./revenue-chart-card";

/** Pure view of the dashboard: period selector plus KPIs, or the error state. */
export function DashboardView({
  period,
  result,
  imports = null,
}: {
  period: DashboardPeriod;
  result: Loaded<Dashboard>;
  /** Recent imports; `null` when the user lacks `imports.read` (the card is hidden). */
  imports?: Loaded<ImportList> | null;
}) {
  return (
    <>
      <PeriodSelector period={period} />
      {result.ok ? (
        <div className="space-y-6">
          {result.data.order_count === 0 ? (
            <p
              role="status"
              className="rounded-2xl border border-dashed bg-card px-6 py-4 text-sm text-muted-foreground"
            >
              No orders in this period. Revenue and order figures are zero.
            </p>
          ) : null}
          <KpiCards data={result.data} />
          <RevenueChartCard data={result.data} />
          <div className="grid gap-6 *:min-w-0 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <LowStockList inventory={result.data.inventory} />
            </div>
            {imports ? <RecentImportsCard result={imports} /> : null}
          </div>
        </div>
      ) : (
        <LoadError
          message={result.message}
          correlationId={result.correlationId}
        />
      )}
    </>
  );
}
