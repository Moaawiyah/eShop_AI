import Link from "next/link";

import { SimulatedNote } from "@/components/catalog/simulated-note";
import { SimulatedPaymentNotice } from "@/components/payment/simulated-payment-notice";
import { Button } from "@/components/ui/button";
import { SIMULATED_ORDER } from "@/lib/catalog/profile-text";
import type { OrderDetail } from "@/lib/api/models";

import { OrderItems, OrderTotals, ShippingAddress } from "./order-parts";

/** Confirmation after a simulated payment was approved. */
export function OrderConfirmation({ order }: { order: OrderDetail }) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <h1 className="text-title font-semibold">Thank you for your order</h1>
      <p className="mt-2">
        Your order number is{" "}
        <span className="font-mono font-semibold">{order.order_number}</span>.
      </p>
      {order.tracking_number ? (
        <p className="mt-1 text-sm text-muted-foreground">
          Simulated tracking number:{" "}
          <span className="font-mono font-medium text-foreground">
            {order.tracking_number}
          </span>
        </p>
      ) : null}
      <SimulatedPaymentNotice className="mt-5" />
      <SimulatedNote text={SIMULATED_ORDER} className="mt-2" />
      <div className="mt-8 space-y-6">
        <OrderItems items={order.items} />
        <div className="grid gap-6 sm:grid-cols-2">
          <ShippingAddress order={order} />
          <OrderTotals order={order} />
        </div>
      </div>
      <div className="mt-8 flex flex-wrap gap-3">
        <Button asChild size="lg" className="h-10 px-4">
          <Link
            href={`/account/orders/${encodeURIComponent(order.order_number)}`}
          >
            View order and tracking
          </Link>
        </Button>
        <Button asChild variant="outline" size="lg" className="h-10 px-4">
          <Link href="/">Continue shopping</Link>
        </Button>
      </div>
    </div>
  );
}
