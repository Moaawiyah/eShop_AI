import type { Metadata } from "next";
import { Suspense } from "react";

import { CartView } from "@/components/cart/cart-view";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { getSession } from "@/lib/auth/session";
import { fetchCart } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Shopping cart" };

async function CartContent() {
  const [cart, signedIn] = await Promise.all([
    fetchCart(),
    getSession().then(
      (session) => session.authenticated,
      () => false,
    ),
  ]);
  return <CartView initial={cart} signedIn={signedIn} />;
}

/** Dynamic: the cart belongs to the visitor's session, never cached. */
export default function CartPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <CartContent />
    </Suspense>
  );
}
