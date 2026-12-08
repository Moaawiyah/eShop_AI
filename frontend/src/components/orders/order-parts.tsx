import { Badge } from "@/components/ui/badge";
import { AddressText } from "@/components/account/address-text";
import type { OrderDetail, OrderStatus } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";
import { ORDER_STATUS } from "@/lib/commerce/order-status";
import { SHIPPING_LABEL } from "@/lib/commerce/shipping";

export function StatusBadge({ status }: { status: OrderStatus }) {
  const { label, variant } = ORDER_STATUS[status];
  return <Badge variant={variant}>{label}</Badge>;
}

type Order = Pick<
  OrderDetail,
  | "items"
  | "subtotal_cents"
  | "shipping_cents"
  | "total_cents"
  | "shipping_method"
  | "shipping_address"
>;

export function OrderItems({ items }: Pick<Order, "items">) {
  return (
    // Focusable so keyboard users can scroll the table sideways on narrow screens.
    <div
      tabIndex={0}
      role="region"
      aria-label="Order items"
      className="relative overflow-x-auto rounded-2xl border bg-card"
    >
      <table className="w-full min-w-96 border-collapse text-sm">
        <caption className="sr-only">Items in this order</caption>
        <thead>
          <tr className="border-b text-left text-muted-foreground">
            <th scope="col" className="px-4 py-2 font-medium">
              Item
            </th>
            <th scope="col" className="px-2 py-2 text-right font-medium">
              Qty
            </th>
            <th scope="col" className="px-2 py-2 text-right font-medium">
              Price
            </th>
            <th scope="col" className="px-4 py-2 text-right font-medium">
              Total
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.sku} className="border-b last:border-0">
              <th scope="row" className="px-4 py-3 text-left font-medium">
                <span className="break-words">{item.product_name}</span>
                <span className="block font-mono text-xs font-normal text-muted-foreground">
                  {item.sku}
                </span>
              </th>
              <td className="px-2 py-3 text-right tabular-nums">
                {item.quantity}
              </td>
              <td className="px-2 py-3 text-right tabular-nums">
                {formatUsd(item.unit_price_cents)}
              </td>
              <td className="px-4 py-3 text-right font-medium tabular-nums">
                {formatUsd(item.line_total_cents)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function OrderTotals({ order }: { order: Order }) {
  return (
    <dl className="space-y-2 rounded-2xl border bg-card p-5 text-sm">
      <div className="flex justify-between">
        <dt>Subtotal</dt>
        <dd className="tabular-nums">{formatUsd(order.subtotal_cents)}</dd>
      </div>
      <div className="flex justify-between">
        <dt>Shipping ({SHIPPING_LABEL[order.shipping_method]})</dt>
        <dd className="tabular-nums">
          {order.shipping_cents === 0
            ? "Free"
            : formatUsd(order.shipping_cents)}
        </dd>
      </div>
      <div className="flex justify-between border-t pt-2 text-base font-semibold">
        <dt>Total</dt>
        <dd className="tabular-nums">{formatUsd(order.total_cents)}</dd>
      </div>
    </dl>
  );
}

export function ShippingAddress({ order }: { order: Order }) {
  return (
    <section
      aria-labelledby="ship-to-heading"
      className="rounded-2xl border bg-card p-5 text-sm"
    >
      <h2 id="ship-to-heading" className="mb-2 text-base font-semibold">
        Shipping address
      </h2>
      <p className="font-medium">{order.shipping_address.full_name}</p>
      <AddressText address={order.shipping_address} />
    </section>
  );
}
