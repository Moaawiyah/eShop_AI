import Link from "next/link";

import { CartNotices } from "@/components/cart/cart-notices";
import { ProductImage } from "@/components/catalog/product-image";
import { SimulatedNote } from "@/components/catalog/simulated-note";
import type { Cart, ShippingMethod } from "@/lib/api/models";
import { SIMULATED_CART } from "@/lib/catalog/profile-text";
import { formatUsd } from "@/lib/format/money";

/** Server totals only: the total is the server's for the chosen method. */
export function OrderSummary({
  cart,
  method,
}: {
  cart: Cart;
  method: ShippingMethod;
}) {
  const option = cart.shipping_options.find((o) => o.method === method);
  return (
    <section
      aria-labelledby="summary-heading"
      className="h-fit rounded-2xl border bg-card p-5"
    >
      <h2 id="summary-heading" className="text-lg font-semibold">
        Order summary
      </h2>
      <ul className="mt-4 divide-y">
        {cart.lines.map((line) => (
          <li key={line.product.product_id} className="flex gap-3 py-3 text-sm">
            <div className="relative size-14 shrink-0 overflow-hidden rounded-lg bg-muted">
              <ProductImage image={line.product.image} sizes="56px" compact />
            </div>
            <div className="min-w-0 flex-1">
              <p className="font-medium break-words">{line.product.name}</p>
              <p className="text-muted-foreground">Qty {line.quantity}</p>
              <CartNotices notices={line.notices} />
            </div>
            <p className="font-medium tabular-nums">
              {formatUsd(line.line_total_cents)}
            </p>
          </li>
        ))}
      </ul>
      <dl className="mt-3 space-y-2 border-t pt-3 text-sm">
        <div className="flex justify-between">
          <dt>Subtotal</dt>
          <dd className="tabular-nums">{formatUsd(cart.subtotal_cents)}</dd>
        </div>
        <div className="flex justify-between">
          <dt>Shipping</dt>
          <dd className="tabular-nums">
            {option
              ? option.price_cents === 0
                ? "Free"
                : formatUsd(option.price_cents)
              : "—"}
          </dd>
        </div>
        <div className="flex justify-between text-base font-semibold">
          <dt>Total</dt>
          <dd className="tabular-nums">
            {option ? formatUsd(option.total_cents) : "—"}
          </dd>
        </div>
      </dl>
      <SimulatedNote text={SIMULATED_CART} className="mt-3" />
      <Link
        href="/cart"
        className="mt-4 inline-block text-sm font-medium text-primary underline underline-offset-4"
      >
        Edit cart
      </Link>
    </section>
  );
}
