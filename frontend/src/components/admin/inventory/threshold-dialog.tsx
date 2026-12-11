"use client";

import { useState } from "react";

import { ActionDialog } from "@/components/admin/action-dialog";
import { Input } from "@/components/ui/input";
import { inventoryApi } from "@/lib/admin/api";
import { MAX_THRESHOLD, parseThreshold } from "@/lib/admin/stock-adjust";
import type { StockItem } from "@/lib/api/models";

/** Edit the low-stock threshold of one product (inventory.write). */
export function ThresholdDialog({ item }: { item: StockItem }) {
  const initial = String(item.low_stock_threshold);
  const [text, setText] = useState(initial);
  const value = parseThreshold(text);
  const name = item.product.name ?? item.product.sku ?? `#${item.product.id}`;
  const id = `threshold-${item.product.id}`;

  return (
    <ActionDialog
      triggerLabel={
        <>
          Threshold<span className="sr-only"> for {name}</span>
        </>
      }
      title={`Low-stock threshold for ${name}`}
      description="Stock at or below this level is shown as low stock."
      confirmLabel="Save threshold"
      pendingLabel="Saving…"
      canConfirm={value !== null && value !== item.low_stock_threshold}
      run={() =>
        value === null
          ? Promise.reject(new Error("invalid"))
          : inventoryApi.setThreshold(item.product.id, value)
      }
      onClosed={() => setText(initial)}
    >
      <div className="space-y-1.5">
        <label htmlFor={id} className="text-sm font-medium">
          Threshold (0 to {MAX_THRESHOLD.toLocaleString("en-US")})
        </label>
        <Input
          id={id}
          inputMode="numeric"
          autoComplete="off"
          value={text}
          onChange={(event) => setText(event.target.value)}
          aria-invalid={value === null}
        />
        {value === null ? (
          <p role="status" className="text-sm font-medium text-destructive">
            Enter a whole number from 0 to{" "}
            {MAX_THRESHOLD.toLocaleString("en-US")}.
          </p>
        ) : null}
      </div>
    </ActionDialog>
  );
}
