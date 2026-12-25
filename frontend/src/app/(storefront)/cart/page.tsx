import type { Metadata } from "next";
import { Suspense } from "react";

import { forCustomer } from "@/components/account/staff-account-notice";
import { CartView } from "@/components/cart/cart-view";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { getSession } from "@/lib/auth/session";
import { fetchCart } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Shopping cart" };

async function CartContent() {
  return forCustomer(
    () =>
      Promise.all([
        fetchCart(),
        getSession().then(
          (session) => session.authenticated,
          () => false,
        ),
      ]),
    ([cart, signedIn]) => <CartView initial={cart} signedIn={signedIn} />,
    { standalone: true },
  );
}

/** Dynamic: the cart belongs to the visitor's session, never cached. */
export default function CartPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <CartContent />
    </Suspense>
  );
}
