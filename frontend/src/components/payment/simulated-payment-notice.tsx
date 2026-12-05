import { InfoIcon } from "lucide-react";

import { cn } from "@/lib/utils";

export const SIMULATED_PAYMENT_NOTICE =
  "Payments are simulated. No real payment is taken and no card details are collected.";

/** Persistent (never dismissible) notice shown on every payment page. */
export function SimulatedPaymentNotice({ className }: { className?: string }) {
  return (
    <div
      role="note"
      className={cn(
        "flex items-start gap-3 rounded-xl border-2 border-primary/60 bg-accent/60 p-4 text-sm font-medium text-accent-foreground",
        className,
      )}
    >
      <InfoIcon
        className="mt-0.5 size-5 shrink-0 text-primary"
        aria-hidden="true"
      />
      <p>{SIMULATED_PAYMENT_NOTICE}</p>
    </div>
  );
}
