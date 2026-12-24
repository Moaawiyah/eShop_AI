"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { formString } from "@/components/forms/form-data";
import { useForm } from "@/components/forms/use-form";
import { useCart } from "@/components/cart/use-cart";
import type {
  Address,
  Cart,
  PaymentOutcome,
  PlaceOrderRequest,
  ShippingMethod,
} from "@/lib/api/models";
import type { FormFailure } from "@/lib/auth/form-errors";
import { ordersApi } from "@/lib/commerce/api";
import {
  readAddress,
  toPostalAddress,
  validateAddress,
  type AddressValues,
} from "@/lib/commerce/address";
import { isIndeterminate, newIdempotencyKey } from "@/lib/commerce/idempotency";
import { describeCommerceError, errorCode } from "@/lib/commerce/messages";

export const OUTCOMES: readonly PaymentOutcome[] = [
  "approved",
  "declined",
  "processing_error",
];

export type FailedPayment = {
  outcome: PaymentOutcome | null;
  orderNumber: string;
};

type Values = {
  address: AddressValues;
  outcome: string;
};

function invalid(fields: Record<string, string>): FormFailure {
  return {
    kind: "validation",
    summary: "Please correct the highlighted fields.",
    fields,
  };
}

/**
 * Checkout state and submit flow. One idempotency key belongs to one order
 * attempt: a retry of the same request after an indeterminate failure reuses
 * it (so the server returns the same order); a definitive answer or a changed
 * request starts a new attempt with a new key. `cart_empty` means the cart was
 * bought or emptied elsewhere: `orderMayExist` then replaces the form.
 */
export function useCheckout(initialCart: Cart, addresses: readonly Address[]) {
  const router = useRouter();
  const cartState = useCart(initialCart);
  const [choice, setChoice] = useState<string>(
    String((addresses.find((a) => a.is_default) ?? addresses[0])?.id ?? "new"),
  );
  const [method, setMethod] = useState<ShippingMethod>("standard");
  const [failed, setFailed] = useState<FailedPayment | null>(null);
  const attempt = useRef<{ fingerprint: string; key: string } | null>(null);
  const { cart } = cartState;
  const [orderMayExist, setOrderMayExist] = useState(false);
  const [server, setServer] = useState(initialCart);
  if (server !== initialCart) {
    setServer(initialCart);
    if (initialCart.lines.length > 0) setOrderMayExist(false);
  }

  const [form, bind] = useForm<Values>({
    describe: describeCommerceError,
    read: (data) => ({
      address: readAddress(data),
      outcome: formString(data, "payment_outcome"),
    }),
    validate: ({ address, outcome }) => {
      if (!OUTCOMES.includes(outcome as PaymentOutcome)) {
        return invalid({
          payment_outcome: "Choose a simulated payment result.",
        });
      }
      if (!cart.shipping_options.some((o) => o.method === method)) {
        return invalid({ shipping_method: "Choose a shipping method." });
      }
      return choice === "new" ? validateAddress(address) : null;
    },
    submit: async ({ address, outcome }) => {
      const option = cart.shipping_options.find((o) => o.method === method);
      if (!option) return;
      const body: PlaceOrderRequest = {
        shipping_method: method,
        payment_outcome: outcome as PaymentOutcome,
        // The server's total for this method; never computed here.
        expected_total_cents: option.total_cents,
        ...(choice === "new"
          ? { shipping_address: toPostalAddress(address) }
          : { address_id: Number(choice) }),
      };
      const fingerprint = JSON.stringify(body);
      if (attempt.current?.fingerprint !== fingerprint) {
        attempt.current = { fingerprint, key: newIdempotencyKey() };
      }
      setFailed(null);
      try {
        const order = await ordersApi.place(body, attempt.current.key);
        attempt.current = null;
        if (order.status === "payment_failed") {
          setFailed({
            outcome: order.payment_outcome,
            orderNumber: order.order_number,
          });
          router.refresh();
          return;
        }
        router.push(
          `/checkout/confirmation/${encodeURIComponent(order.order_number)}`,
        );
        router.refresh();
        return "keep-pending";
      } catch (error) {
        if (!isIndeterminate(error)) attempt.current = null;
        const code = errorCode(error);
        if (code === "cart_empty") setOrderMayExist(true);
        if (code === "cart_changed" || code === "cart_empty") {
          await cartState.reload();
        }
        throw error;
      }
    },
    onUnauthenticated: () => {
      router.replace("/sign-in?next=/checkout");
      router.refresh();
    },
  });

  return {
    cartState,
    form,
    bind,
    choice,
    setChoice,
    method,
    setMethod,
    failed,
    orderMayExist,
    dismissFailure: () => setFailed(null),
  };
}
