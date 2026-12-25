import Link from "next/link";

import {
  OrderItems,
  OrderTotals,
  ShippingAddress,
  StatusBadge,
} from "@/components/orders/order-parts";
import { TrackingTimeline } from "@/components/orders/tracking-timeline";
import type { AdminOrderDetail } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { OrderPayments } from "./order-payments";
import { TransitionActions } from "./transition-actions";

/** Pure view of one order for back-office staff. */
export function AdminOrderDetailView({
  order,
  canWrite,
}: {
  order: AdminOrderDetail;
  canWrite: boolean;
}) {
  return (
    <div className="space-y-6">
      <div>
        <Link
          href="/admin/orders"
          className="text-sm font-medium text-primary underline underline-offset-4"
        >
          All orders
        </Link>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <h1 className="text-title font-semibold">
            Order <span className="font-mono">{order.order_number}</span>
          </h1>
          <StatusBadge status={order.status} />
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          Placed {formatDateTime(order.created_at)} by{" "}
          {order.customer ? (
            <>
              <Link
                href={`/admin/customers/${order.customer.id}`}
                className="text-primary underline underline-offset-4"
              >
                {order.customer.masked_name}
              </Link>{" "}
              ({order.customer.masked_email})
            </>
          ) : (
            "a removed account"
          )}
        </p>
      </div>
      {canWrite ? <TransitionActions order={order} /> : null}
      <OrderItems items={order.items} />
      <div className="grid gap-6 sm:grid-cols-2">
        <ShippingAddress order={order} />
        <OrderTotals order={order} />
      </div>
      <OrderPayments payments={order.payments} />
      <TrackingTimeline
        timeline={order.timeline}
        trackingNumber={order.tracking_number}
      />
    </div>
  );
}
