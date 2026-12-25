import type { Metadata } from "next";
import { Suspense } from "react";

import { forCustomer } from "@/components/account/staff-account-notice";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { WishlistView } from "@/components/wishlist/wishlist-view";
import { requireCustomer } from "@/lib/auth/require-customer";
import { fetchWishlist } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Your wishlist" };

async function WishlistContent() {
  await requireCustomer("/account/wishlist");
  return forCustomer(
    fetchWishlist,
    ({ items }) => <WishlistView initial={items} />,
    { standalone: true },
  );
}

export default function WishlistPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <Suspense fallback={<PageSkeleton />}>
        <WishlistContent />
      </Suspense>
    </div>
  );
}
