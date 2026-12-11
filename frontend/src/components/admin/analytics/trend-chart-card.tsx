import type { Analytics } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { formatChange, shortDay } from "./format";
import { TrendChartLoader } from "./trend-chart-loader";

/**
 * Revenue per bucket. The chart is hidden from assistive technology; the summary and the
 * visually hidden table carry the same figures as text.
 */
export function TrendChartCard({ data }: { data: Analytics }) {
  const unit = data.granularity === "week" ? "week" : "day";
  const { comparison } = data;
  return (
    <section
      aria-labelledby="trend-heading"
      className="rounded-2xl border bg-card p-5"
    >
      <h2 id="trend-heading" className="text-lg font-semibold">
        Revenue by {unit}
      </h2>
      <p className="mt-1 text-sm text-muted-foreground">
        {formatUsd(data.revenue_cents)} from {data.order_count} orders,{" "}
        {data.window.start} to {data.window.end} (UTC
        {unit === "week" ? ", weeks start on Monday" : ""}).
      </p>
      {comparison ? (
        <p className="mt-1 text-sm">
          Previous period ({comparison.start} to {comparison.end}):{" "}
          {formatUsd(comparison.revenue_cents)} from {comparison.order_count}{" "}
          orders. Revenue {formatChange(comparison.revenue_change_pct)}, orders{" "}
          {formatChange(comparison.order_count_change_pct)}.
        </p>
      ) : null}
      <div className="mt-4 h-60" aria-hidden="true">
        <TrendChartLoader points={data.trend} />
      </div>
      <table className="sr-only">
        <caption>Revenue and orders per UTC {unit}</caption>
        <thead>
          <tr>
            <th scope="col">{unit === "week" ? "Week starting" : "Day"}</th>
            <th scope="col">Revenue</th>
            <th scope="col">Orders</th>
          </tr>
        </thead>
        <tbody>
          {data.trend.map((point) => (
            <tr key={point.bucket_start}>
              <th scope="row">{shortDay(point.bucket_start)}</th>
              <td>{formatUsd(point.revenue_cents)}</td>
              <td>{point.order_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
