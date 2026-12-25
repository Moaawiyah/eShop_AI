import Link from "next/link";

import { TableHead, TableRegion } from "@/components/admin/data-table";
import { EmptyTable } from "@/components/admin/load-error";
import { StatusBadge } from "@/components/orders/order-parts";
import type { AdminOrderSummary } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";
import { formatUsd } from "@/lib/format/money";

const COLUMNS = ["Order", "Placed", "Customer", "Status", "Items", "Total"];

export function OrdersTable({
  items,
}: {
  items: readonly AdminOrderSummary[];
}) {
  if (items.length === 0) {
    return (
      <EmptyTable
        title="No orders found"
        hint="Try different filters or a wider date range."
      />
    );
  }
  return (
    <TableRegion label="Orders, newest first">
      <TableHead columns={COLUMNS} />
      <tbody className="divide-y align-top">
        {items.map((order) => (
          <tr key={order.order_number}>
            <th scope="row" className="px-4 py-3 font-medium">
              <Link
                href={`/admin/orders/${encodeURIComponent(order.order_number)}`}
                className="font-mono text-primary underline underline-offset-4"
              >
                {order.order_number}
              </Link>
            </th>
            <td className="px-4 py-3 whitespace-nowrap">
              <time dateTime={order.created_at}>
                {formatDateTime(order.created_at)}
              </time>
            </td>
            <td className="px-4 py-3 break-words">
              {order.customer ? (
                <>
                  {order.customer.masked_name}
                  <span className="block text-xs text-muted-foreground">
                    {order.customer.masked_email}
                  </span>
                </>
              ) : (
                "Account removed"
              )}
            </td>
            <td className="px-4 py-3">
              <StatusBadge status={order.status} />
            </td>
            <td className="px-4 py-3 tabular-nums">{order.item_count}</td>
            <td className="px-4 py-3 font-medium tabular-nums">
              {formatUsd(order.total_cents)}
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
