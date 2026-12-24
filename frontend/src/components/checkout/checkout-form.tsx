"use client";

import { useRef } from "react";

import { CartStatus } from "@/components/cart/cart-status";
import { EmptyState } from "@/components/cart/empty-state";
import { PriceChangeBanner } from "@/components/cart/price-change-banner";
import { ErrorSummary } from "@/components/forms/error-summary";
import { Button } from "@/components/ui/button";
import type { Address, Cart } from "@/lib/api/models";

import { AddressStep } from "./address-step";
import { OrderSummary } from "./order-summary";
import { PaymentFailed } from "./payment-failed";
import { PaymentStep, ShippingStep } from "./shipping-payment-steps";
import { useCheckout } from "./use-checkout";

type CheckoutFormProps = {
  initialCart: Cart;
  addresses: readonly Address[];
};

/** Nothing to order, also when the cart was bought from another tab. */
function EmptyCheckout({ orderMayExist }: { orderMayExist: boolean }) {
  return (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
      <h1 className="mb-6 text-title font-semibold">Checkout</h1>
      {orderMayExist ? (
        <div role="alert">
          <EmptyState
            title="Your cart is empty"
            actionHref="/account/orders"
            actionLabel="View order history"
          >
            An order may already have been placed, for example in another tab.
            Check your order history before ordering again.
          </EmptyState>
        </div>
      ) : (
        <EmptyState title="Your cart is empty">
          Add a product to your cart before checking out.
        </EmptyState>
      )}
    </div>
  );
}

export function CheckoutForm({ initialCart, addresses }: CheckoutFormProps) {
  const c = useCheckout(initialCart, addresses);
  const { cart, busy, status, error, acknowledge } = c.cartState;
  const { failure, pending } = c.form;
  const submit = useRef<HTMLButtonElement>(null);
  const fields = failure?.fields ?? {};

  if (c.orderMayExist || cart.lines.length === 0) {
    return <EmptyCheckout orderMayExist={c.orderMayExist} />;
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <h1 className="mb-6 text-title font-semibold">Checkout</h1>
      <CartStatus status={status} error={error} />
      <div className="grid gap-8 lg:grid-cols-[1fr_24rem]">
        <form
          onSubmit={c.bind.onSubmit}
          noValidate
          className="space-y-8"
          aria-label="Checkout"
        >
          {c.failed ? (
            <PaymentFailed
              failure={c.failed}
              onRetry={() => {
                c.dismissFailure();
                submit.current?.focus();
              }}
            />
          ) : null}
          <ErrorSummary message={failure?.summary ?? null} />
          <PriceChangeBanner
            cart={cart}
            busy={busy}
            onAccept={() => void acknowledge()}
          />
          <AddressStep
            addresses={addresses}
            choice={c.choice}
            onChoice={c.setChoice}
            errors={fields}
          />
          <ShippingStep
            options={cart.shipping_options}
            method={c.method}
            onMethod={c.setMethod}
          />
          <PaymentStep error={fields.payment_outcome} />
          <Button
            ref={submit}
            type="submit"
            size="lg"
            className="h-11 w-full text-base sm:w-auto sm:px-8"
            disabled={pending}
            aria-busy={pending}
          >
            {pending ? "Placing order…" : "Place order"}
          </Button>
        </form>
        <OrderSummary cart={cart} method={c.method} />
      </div>
    </div>
  );
}
