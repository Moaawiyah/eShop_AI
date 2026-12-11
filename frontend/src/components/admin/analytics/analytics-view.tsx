import { LoadError } from "@/components/admin/load-error";
import type { AnalyticsQuery } from "@/lib/admin/analytics-query";
import type { Loaded } from "@/lib/admin/load";
import type { Analytics } from "@/lib/api/models";

import { RangeSelector } from "./range-selector";
import { CategoryPerformance, TopProducts } from "./sales-tables";
import { TrendChartCard } from "./trend-chart-card";

/** Pure view of the analytics page: range controls plus results, empty or error state. */
export function AnalyticsView({
  query,
  result,
}: {
  query: AnalyticsQuery;
  result: Loaded<Analytics>;
}) {
  return (
    <>
      <RangeSelector query={query} />
      {!result.ok ? (
        <LoadError
          message={result.message}
          correlationId={result.correlationId}
        />
      ) : result.data.order_count === 0 ? (
        <p
          role="status"
          className="rounded-2xl border border-dashed bg-card px-6 py-12 text-center text-sm text-muted-foreground"
        >
          No sales in this range
        </p>
      ) : (
        <div className="space-y-6">
          <TrendChartCard data={result.data} />
          <TopProducts data={result.data} />
          <CategoryPerformance data={result.data} />
        </div>
      )}
    </>
  );
}
