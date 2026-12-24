import type { Metadata } from "next";
import { Suspense } from "react";

import { CheckoutForm } from "@/components/checkout/checkout-form";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { requireCustomer } from "@/lib/auth/require-customer";
import { fetchAddresses, fetchCart } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Checkout" };

async function CheckoutContent() {
  await requireCustomer("/checkout");
  const [cart, addresses] = await Promise.all([fetchCart(), fetchAddresses()]);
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
