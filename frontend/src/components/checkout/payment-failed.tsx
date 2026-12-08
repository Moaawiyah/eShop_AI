import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";

import type { FailedPayment } from "./use-checkout";

const TEXT = {
  declined: "The simulated payment was declined.",
  processing_error: "The simulated payment hit a processing error.",
} as const;

/** Failure state: the cart is kept and nothing was charged. */
export function PaymentFailed({
  failure,
  onRetry,
}: {
  failure: FailedPayment;
  onRetry: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [failure]);
  const text =
    failure.outcome === "declined" || failure.outcome === "processing_error"
      ? TEXT[failure.outcome]
      : "The simulated payment did not go through.";
  return (
    <div
      role="alert"
      className="rounded-xl border border-destructive/40 bg-destructive/10 p-4"
    >
      <h2
        ref={heading}
        tabIndex={-1}
        className="text-lg font-semibold text-destructive outline-none"
      >
        Payment not completed
      </h2>
      <p className="mt-1 text-sm">
        {text} No real payment was taken, your cart is unchanged and you can try
        again. Reference: {failure.orderNumber}.
      </p>
      <Button type="button" size="lg" className="mt-3" onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}
