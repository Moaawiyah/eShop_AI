import { getSession } from "@/lib/auth/session";
import { fetchWishlist } from "@/lib/commerce/server";

import { WishlistSignInLink, WishlistToggle } from "./wishlist-toggle";

type WishlistSlotProps = { productId: number; slug: string; name: string };

/** `null` for a guest or when the session or list cannot be read. */
async function savedState(productId: number): Promise<boolean | null> {
  try {
    const session = await getSession();
    if (!session.authenticated || !session.user) return null;
    const { items } = await fetchWishlist();
    return items.some((item) => item.product.product_id === productId);
  } catch {
    return null;
  }
}

/**
 * Session-aware wishlist control for the (public, cacheable) product page;
 * render it inside Suspense. A failed read falls back to the guest link.
 */
export async function WishlistSlot({
  productId,
  slug,
  name,
}: WishlistSlotProps) {
  const saved = await savedState(productId);
  return saved === null ? (
    <WishlistSignInLink slug={slug} />
  ) : (
    <WishlistToggle productId={productId} name={name} initiallySaved={saved} />
  );
}
