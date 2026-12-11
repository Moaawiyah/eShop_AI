import type { ReactNode } from "react";

import type { Dashboard } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

function Kpi({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: ReactNode;
}) {
  return (
    <div className="rounded-2xl border bg-card p-5 text-card-foreground shadow-sm">
      <dt className="text-sm font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-2 text-3xl font-semibold tracking-tight tabular-nums">
        {value}
      </dd>
      {hint ? (
        <dd className="mt-1 text-xs text-muted-foreground">{hint}</dd>
      ) : null}
    </div>
  );
}

/** Revenue, orders, average order value and low-stock count. */
export function KpiCards({ data }: { data: Dashboard }) {
  const { excluded_orders: ex, inventory } = data;
  const excluded =
    ex.pending_payment + ex.payment_failed + ex.cancelled + ex.refunded;
  return (
    <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Kpi
        label="Simulated revenue"
        value={formatUsd(data.revenue_cents)}
        hint="Paid, processing, shipped and delivered orders"
      />
      <Kpi
        label="Orders"
        value={String(data.order_count)}
        hint={`${excluded} not counted: ${ex.pending_payment} pending, ${ex.payment_failed} declined, ${ex.cancelled} cancelled, ${ex.refunded} refunded`}
      />
      <Kpi
        label="Average order value"
        value={formatUsd(data.average_order_value_cents)}
        hint="Revenue divided by orders, rounded down"
      />
      <Kpi
        label="Low-stock products"
        value={String(inventory.low_stock_count)}
        hint={`${inventory.out_of_stock_count} out of stock (active products)`}
      />
    </dl>
  );
}
