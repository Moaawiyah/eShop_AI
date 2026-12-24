import Link from "next/link";

import { SimulatedNote } from "@/components/catalog/simulated-note";
import { Button } from "@/components/ui/button";
import type { Cart } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { SHIPPING_LABEL } from "@/lib/commerce/shipping";
import { SIMULATED_CART } from "@/lib/catalog/profile-text";

/** Server-computed totals; nothing is calculated in the browser. */
export function CartSummary({
  cart,
  signedIn,
}: {
  cart: Cart;
  signedIn: boolean;
}) {
  return (
    <section
      aria-labelledby="cart-summary-heading"
      className="h-fit rounded-2xl border bg-card p-5"
    >
      <h2 id="cart-summary-heading" className="text-lg font-semibold">
        Order summary
      </h2>
      <dl className="mt-4 space-y-2 text-sm">
        <div className="flex justify-between gap-4">
          <dt>
            Subtotal ({cart.item_count}{" "}
            {cart.item_count === 1 ? "item" : "items"})
          </dt>
          <dd className="font-medium tabular-nums">
            {formatUsd(cart.subtotal_cents)}
          </dd>
        </div>
      </dl>
      <h3 className="mt-5 text-sm font-semibold">Shipping options</h3>
      <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
        {cart.shipping_options.map((option) => (
          <li key={option.method} className="flex justify-between gap-4">
            <span>{SHIPPING_LABEL[option.method]}</span>
            <span className="tabular-nums">
              {option.price_cents === 0
                ? "Free"
                : formatUsd(option.price_cents)}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted-foreground">
        Shipping is chosen at checkout. No tax is calculated.
      </p>
      <SimulatedNote text={SIMULATED_CART} className="mt-2" />
      <Button asChild size="lg" className="mt-5 h-10 w-full">
        <Link href={signedIn ? "/checkout" : "/sign-in?next=/checkout"}>
          {signedIn ? "Proceed to checkout" : "Sign in to check out"}
        </Link>
      </Button>
    </section>
  );
}
