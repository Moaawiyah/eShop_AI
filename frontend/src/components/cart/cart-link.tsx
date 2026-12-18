import { pluralize } from "@/lib/format/plural";
import { ShoppingCartIcon } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { Button } from "@/components/ui/button";
import { isStaff } from "@/lib/admin/permissions";
import { getSession } from "@/lib/auth/session";
import { fetchCart } from "@/lib/commerce/server";

/** Pure view; `count` is null while unknown (loading or unavailable). */
export function CartLinkView({ count }: { count: number | null }) {
  const label =
    count === null ? "Cart" : `Cart, ${count} ${pluralize(count, "item")}`;
  return (
    <Button asChild variant="ghost" size="lg" className="relative px-2">
      <Link href="/cart" aria-label={label}>
        <ShoppingCartIcon aria-hidden="true" />
        {count !== null && count > 0 ? (
          <span
            aria-hidden="true"
            className="min-w-5 rounded-full bg-primary px-1.5 text-center text-xs font-semibold text-primary-foreground tabular-nums"
          >
            {count > 99 ? "99+" : count}
          </span>
        ) : null}
      </Link>
    </Button>
  );
}

export async function CartCount() {
  let count: number | null = null;
  try {
    // Back-office accounts cannot shop (403 back_office_account): no cart.
    if (isStaff(await getSession())) return null;
    count = (await fetchCart()).item_count;
  } catch {
    count = null; // the header must survive a failed read
  }
  return <CartLinkView count={count} />;
}

/** Header cart link with the item count (dynamic: reads the session cookie). */
export function CartLink() {
  return (
    <Suspense fallback={<CartLinkView count={null} />}>
      <CartCount />
    </Suspense>
  );
}
