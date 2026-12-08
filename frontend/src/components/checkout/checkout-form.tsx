"use client";

import { useRef } from "react";

import { CartStatus } from "@/components/cart/cart-status";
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

export function CheckoutForm({ initialCart, addresses }: CheckoutFormProps) {
  const c = useCheckout(initialCart, addresses);
  const { cart, busy, status, error, acknowledge } = c.cartState;
  const { failure, pending } = c.form;
  const submit = useRef<HTMLButtonElement>(null);
  const fields = failure?.fields ?? {};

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
