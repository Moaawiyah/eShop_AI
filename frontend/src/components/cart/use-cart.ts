"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import type { Cart, CartLine } from "@/lib/api/models";
import { cartApi } from "@/lib/commerce/api";
import { cartActionError, errorCode } from "@/lib/commerce/messages";

/**
 * Cart state for the cart and checkout pages. The server answers every
 * mutation with the whole cart, which replaces the local copy; the header
 * count is refreshed through the router. One mutation runs at a time. A newer
 * server cart (a refresh or a revisit) replaces the local copy too.
 */
export function useCart(initial: Cart) {
  const router = useRouter();
  const [cart, setCart] = useState(initial);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [server, setServer] = useState(initial);
  if (server !== initial) {
    setServer(initial);
    setCart(initial);
  }

  /** After a refused change; if reading fails too, the old list stays. */
  async function resync(): Promise<void> {
    try {
      setCart(await cartApi.get());
      router.refresh();
    } catch {
      // the message already asks the shopper to check the cart
    }
  }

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
      setError(cartActionError(failure));
      if (errorCode(failure) === "cart_changed") await resync();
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
