"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmAction } from "@/components/account/confirm-action";
import { ordersApi } from "@/lib/commerce/api";

/**
 * Stays mounted across the refresh that follows a cancellation so its
 * confirmation message is announced (the order is then no longer cancellable).
 */
export function CancelOrder({
  orderNumber,
  cancellable,
}: {
  orderNumber: string;
  cancellable: boolean;
}) {
  const router = useRouter();
  const [cancelled, setCancelled] = useState(false);

  return (
    <div>
      <p role="status" className="text-sm font-medium">
        {cancelled ? "Your order was cancelled." : null}
      </p>
      {cancellable && !cancelled ? (
        <ConfirmAction
          label="Cancel order"
          target={orderNumber}
          question={`Cancel order ${orderNumber}? This cannot be undone.`}
          confirmLabel="Yes, cancel order"
          keepLabel="Keep order"
          pendingLabel="Cancelling…"
          onConfirm={async () => {
            try {
              await ordersApi.cancel(orderNumber);
              setCancelled(true);
            } finally {
              router.refresh(); // reflect the server's state either way
            }
          }}
        />
      ) : null}
    </div>
  );
}
