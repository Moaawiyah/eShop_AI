import type { Dashboard } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { RevenueChartLoader } from "./revenue-chart-loader";

/**
 * Revenue per day. The chart is hidden from assistive technology; the summary and the
 * visually hidden table carry the same figures as text.
 */
export function RevenueChartCard({ data }: { data: Dashboard }) {
  const days = data.daily;
  const best = [...days].sort((a, b) => b.revenue_cents - a.revenue_cents)[0];
  return (
    <section
      aria-labelledby="chart-heading"
      className="rounded-2xl border bg-card p-5"
    >
      <h2 id="chart-heading" className="text-lg font-semibold">
        Revenue by day
      </h2>
      {data.order_count > 0 && best ? (
        <>
          <p className="mt-1 text-sm text-muted-foreground">
            {formatUsd(data.revenue_cents)} over {days.length} days (UTC).
            Highest day: {best.date}, {formatUsd(best.revenue_cents)}.
          </p>
          <div className="mt-4 h-60" aria-hidden="true">
            <RevenueChartLoader days={days} />
          </div>
          <table className="sr-only">
            <caption>Revenue and orders per UTC day</caption>
            <thead>
              <tr>
                <th scope="col">Day</th>
                <th scope="col">Revenue</th>
                <th scope="col">Orders</th>
              </tr>
            </thead>
            <tbody>
              {days.map((day) => (
                <tr key={day.date}>
                  <th scope="row">{day.date}</th>
                  <td>{formatUsd(day.revenue_cents)}</td>
                  <td>{day.order_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p className="mt-4 text-sm text-muted-foreground">
          No orders in this period.
        </p>
      )}
    </section>
  );
}
