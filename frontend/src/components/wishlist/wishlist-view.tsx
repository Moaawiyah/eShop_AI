"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { CartStatus } from "@/components/cart/cart-status";
import { EmptyState } from "@/components/cart/empty-state";
import { AvailabilityBadge } from "@/components/catalog/availability-badge";
import { ProductImage } from "@/components/catalog/product-image";
import { SimulatedNote } from "@/components/catalog/simulated-note";
import { Button } from "@/components/ui/button";
import type { WishlistEntry } from "@/lib/api/models";
import { wishlistApi } from "@/lib/commerce/api";
import { actionError } from "@/lib/commerce/messages";
import { formatUsd } from "@/lib/format/money";

export function WishlistView({
  initial,
}: {
  initial: readonly WishlistEntry[];
}) {
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);

  async function run(action: () => Promise<void>, done: string): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    try {
      await action();
      setItems((await wishlistApi.list()).items);
      setStatus(done);
      router.refresh(); // header cart count
      heading.current?.focus();
    } catch (failure) {
      setError(actionError(failure));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <h1
        ref={heading}
        tabIndex={-1}
        className="text-title font-semibold outline-none"
      >
        Your wishlist
      </h1>
      <CartStatus status={status} error={error} />
      {items.length === 0 ? (
        <EmptyState title="Your wishlist is empty">
          Save products you like and find them here later.
        </EmptyState>
      ) : (
        <ul
          className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
          aria-label="Wishlist"
        >
          {items.map(({ product }) => (
            <li
              key={product.product_id}
              className="flex flex-col overflow-hidden rounded-2xl border bg-card"
            >
              <div className="relative aspect-square bg-muted">
                <ProductImage
                  image={product.image}
                  sizes="(min-width: 1024px) 25vw, 50vw"
                />
              </div>
              <div className="flex flex-1 flex-col gap-2 p-4">
                <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                  {product.brand_name}
                </p>
                <Link
                  href={`/p/${encodeURIComponent(product.slug)}`}
                  className="font-medium break-words hover:underline"
                >
                  {product.name}
                </Link>
                <p className="font-semibold tabular-nums">
                  {formatUsd(product.unit_price_cents)}
                </p>
                <SimulatedNote />
                <AvailabilityBadge availability={product.availability} />
                <div className="mt-auto flex flex-wrap gap-2 pt-2">
                  <Button
                    type="button"
                    size="lg"
                    disabled={busy || product.availability === "out_of_stock"}
                    onClick={() =>
                      void run(async () => {
                        await wishlistApi.moveToCart(product.product_id);
                      }, `Moved ${product.name} to your cart.`)
                    }
                  >
                    Move to cart
                    <span className="sr-only">: {product.name}</span>
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="lg"
                    disabled={busy}
                    onClick={() =>
                      void run(async () => {
                        await wishlistApi.remove(product.product_id);
                      }, `Removed ${product.name} from your wishlist.`)
                    }
                  >
                    Remove
                    <span className="sr-only">: {product.name}</span>
                  </Button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
