"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import type { Cart, CartLine } from "@/lib/api/models";
import { cartApi } from "@/lib/commerce/api";
import { actionError } from "@/lib/commerce/messages";

/**
 * Cart state for the cart and checkout pages. The server answers every
 * mutation with the whole cart, which replaces the local copy; the header
 * count is refreshed through the router. One mutation runs at a time.
 */
export function useCart(initial: Cart) {
  const router = useRouter();
  const [cart, setCart] = useState(initial);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);

  async function run(
    action: () => Promise<Cart>,
    done: string | null,
  ): Promise<boolean> {
    if (lock.current) return false;
    lock.current = true;
    setBusy(true);
    setError(null);
    try {
      setCart(await action());
      setStatus(done);
      router.refresh();
      return true;
    } catch (failure) {
      setError(actionError(failure));
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return {
    cart,
    status,
    error,
    busy,
    setQuantity: (line: CartLine, quantity: number) =>
      run(
        () => cartApi.setQuantity(line.product.product_id, quantity),
        `Quantity of ${line.product.name} is now ${quantity}.`,
      ),
    remove: (line: CartLine) =>
      run(
        () => cartApi.remove(line.product.product_id),
        `Removed ${line.product.name} from your cart.`,
      ),
    acknowledge: () =>
      run(() => cartApi.acknowledge(), "Updated prices accepted."),
    /** Re-reads the cart, e.g. after the server reported `cart_changed`. */
    reload: () => run(() => cartApi.get(), null),
  };
}
