import type { Metadata } from "next";
import { Suspense } from "react";

import { EmptyState } from "@/components/cart/empty-state";
import { CheckoutForm } from "@/components/checkout/checkout-form";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { requireCustomer } from "@/lib/auth/require-customer";
import { fetchAddresses, fetchCart } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Checkout" };

async function CheckoutContent() {
  await requireCustomer("/checkout");
  const [cart, addresses] = await Promise.all([fetchCart(), fetchAddresses()]);
  if (cart.lines.length === 0) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
        <h1 className="mb-6 text-title font-semibold">Checkout</h1>
        <EmptyState title="Your cart is empty">
          Add a product to your cart before checking out.
        </EmptyState>
      </div>
    );
  }
  return <CheckoutForm initialCart={cart} addresses={addresses.items} />;
}

/** Customers only (signed-out visitors are sent to sign in); never cached. */
export default function CheckoutPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <CheckoutContent />
    </Suspense>
  );
}
