"use client";

import { useRef } from "react";

import type { Cart } from "@/lib/api/models";

import { CartLineItem } from "./cart-line-item";
import { CartStatus } from "./cart-status";
import { CartSummary } from "./cart-summary";
import { EmptyState } from "./empty-state";
import { PriceChangeBanner } from "./price-change-banner";
import { useCart } from "./use-cart";

/** The cart page body: the server's cart in, server answers back. */
export function CartView({
  initial,
  signedIn,
}: {
  initial: Cart;
  signedIn: boolean;
}) {
  const { cart, status, error, busy, setQuantity, remove, acknowledge } =
    useCart(initial);
  const heading = useRef<HTMLHeadingElement>(null);

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <h1
        ref={heading}
        tabIndex={-1}
        className="mb-6 text-title font-semibold outline-none"
      >
        Shopping cart
      </h1>
      <CartStatus status={status} error={error} />
      {cart.lines.length === 0 ? (
        <EmptyState title="Your cart is empty">
          Add a product to start an order. Your cart is kept while you browse.
        </EmptyState>
      ) : (
        <div className="grid gap-8 lg:grid-cols-[1fr_22rem]">
          <div>
            <PriceChangeBanner
              cart={cart}
              busy={busy}
              onAccept={() => void acknowledge()}
            />
            <ul className="divide-y border-y" aria-label="Cart items">
              {cart.lines.map((line) => (
                <CartLineItem
                  key={line.product.product_id}
                  line={line}
                  busy={busy}
                  onQuantity={(l, q) => void setQuantity(l, q)}
                  onRemove={(l) =>
                    void remove(l).then((ok) => ok && heading.current?.focus())
                  }
                />
              ))}
            </ul>
          </div>
          <CartSummary cart={cart} signedIn={signedIn} />
        </div>
      )}
    </div>
  );
}
