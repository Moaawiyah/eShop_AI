import Link from "next/link";

import { SimulatedNote } from "@/components/catalog/simulated-note";
import { SimulatedPaymentNotice } from "@/components/payment/simulated-payment-notice";
import { SIMULATED_ORDER } from "@/lib/catalog/profile-text";
import type { OrderDetail } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { CancelOrder } from "./cancel-order";
import {
  OrderItems,
  OrderTotals,
  ShippingAddress,
  StatusBadge,
} from "./order-parts";
import { TrackingTimeline } from "./tracking-timeline";

export function OrderDetailView({ order }: { order: OrderDetail }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <Link
        href="/account/orders"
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
        Placed {formatDateTime(order.created_at)}
      </p>
      <SimulatedPaymentNotice className="mt-5" />
      <SimulatedNote text={SIMULATED_ORDER} className="mt-2" />
      <div className="mt-5">
        <CancelOrder
          orderNumber={order.order_number}
          cancellable={order.cancellable}
        />
      </div>
      <div className="mt-8 space-y-6">
        <OrderItems items={order.items} />
        <div className="grid gap-6 sm:grid-cols-2">
          <ShippingAddress order={order} />
          <OrderTotals order={order} />
        </div>
        <TrackingTimeline
          timeline={order.timeline}
          trackingNumber={order.tracking_number}
        />
      </div>
    </div>
  );
}
