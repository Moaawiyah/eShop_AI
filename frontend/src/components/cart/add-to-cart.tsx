"use client";

import { ShoppingCartIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import type { Availability } from "@/lib/api/models";
import { cartApi } from "@/lib/commerce/api";
import { cartActionError, errorCode } from "@/lib/commerce/messages";

import { CartStatus } from "./cart-status";
import { QuantitySelect } from "./quantity-select";

type AddToCartProps = {
  productId: number;
  name: string;
  availability: Availability;
};

/** Quantity and add button for the product page (guests have a cart too). */
export function AddToCart({ productId, name, availability }: AddToCartProps) {
  const router = useRouter();
  const [quantity, setQuantity] = useState(1);
  const [pending, setPending] = useState(false);
  const [added, setAdded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);

  if (availability === "out_of_stock") {
    return (
      <p className="text-sm font-medium text-muted-foreground">
        This product is currently unavailable.
      </p>
    );
  }

  async function add(): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    setAdded(null);
    try {
      const cart = await cartApi.get();
      const current =
        cart.lines.find((line) => line.product.product_id === productId)
          ?.quantity ?? 0;
      // The server enforces limits; adding accumulates onto the line.
      await cartApi.setQuantity(productId, current + quantity);
      setAdded(`Added ${quantity} × ${name} to your cart.`);
      router.refresh();
    } catch (failure) {
      setError(cartActionError(failure));
      if (errorCode(failure) === "cart_changed") router.refresh();
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <QuantitySelect
          id={`add-qty-${productId}`}
          label="Quantity"
          value={quantity}
          disabled={pending}
          onChange={setQuantity}
        />
        <Button
          type="button"
          size="lg"
          className="h-10 px-4"
          disabled={pending}
          aria-busy={pending}
          onClick={() => void add()}
        >
          <ShoppingCartIcon aria-hidden="true" />
          {pending ? "Adding…" : "Add to cart"}
        </Button>
      </div>
      <CartStatus status={added} error={error} />
      {added ? (
        <Link
          href="/cart"
          className="text-sm font-medium text-primary underline underline-offset-4"
        >
          View cart
        </Link>
      ) : null}
    </div>
  );
}
