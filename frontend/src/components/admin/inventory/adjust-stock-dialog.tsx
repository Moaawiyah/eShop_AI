"use client";

import { useState } from "react";

import { ActionDialog } from "@/components/admin/action-dialog";
import { SELECT_CLASS } from "@/components/admin/filter-form";
import { Input } from "@/components/ui/input";
import { inventoryApi } from "@/lib/admin/api";
import { ADJUSTMENT_REASONS, checkAdjustment } from "@/lib/admin/stock-adjust";
import type { StockItem } from "@/lib/api/models";

const NOTE_MAX = 500;

/** Adjust stock by a signed change with a required reason (inventory.write). */
export function AdjustStockDialog({ item }: { item: StockItem }) {
  const [delta, setDelta] = useState("");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const check = checkAdjustment(delta, reason, item.on_hand);
  const name = item.product.name ?? item.product.sku ?? `#${item.product.id}`;
  const reasonMissing = delta.trim() !== "" && reason === "";

  function reset(): void {
    setDelta("");
    setReason("");
    setNote("");
  }

  return (
    <ActionDialog
      triggerLabel={
        <>
          Adjust<span className="sr-only"> stock for {name}</span>
        </>
      }
      title={`Adjust stock for ${name}`}
      description={`Currently ${item.on_hand} on hand. Enter a positive or negative change and choose a reason.`}
      confirmLabel="Save adjustment"
      pendingLabel="Saving…"
      canConfirm={check.ok}
      run={() => {
        if (!check.ok) return Promise.reject(new Error("invalid"));
        return inventoryApi.adjust(item.product.id, {
          delta: check.delta,
          reason: check.reason,
          note: note.trim() || null,
        });
      }}
      onClosed={reset}
    >
      <div className="space-y-3">
        <div className="space-y-1.5">
          <label
            htmlFor={`delta-${item.product.id}`}
            className="text-sm font-medium"
          >
            Change (units)
          </label>
          <Input
            id={`delta-${item.product.id}`}
            inputMode="numeric"
            autoComplete="off"
            value={delta}
            onChange={(event) => setDelta(event.target.value)}
            aria-invalid={check.ok ? undefined : check.error !== null}
            aria-describedby={`adjust-hint-${item.product.id}`}
          />
        </div>
        <div className="space-y-1.5">
          <label
            htmlFor={`reason-${item.product.id}`}
            className="text-sm font-medium"
          >
            Reason (required)
          </label>
          <select
            id={`reason-${item.product.id}`}
            required
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            className={SELECT_CLASS}
          >
            <option value="">Choose a reason</option>
            {ADJUSTMENT_REASONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label} ({option.hint})
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1.5">
          <label
            htmlFor={`note-${item.product.id}`}
            className="text-sm font-medium"
          >
            Note (optional)
          </label>
          <Input
            id={`note-${item.product.id}`}
            maxLength={NOTE_MAX}
            autoComplete="off"
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </div>
        <p
          id={`adjust-hint-${item.product.id}`}
          role="status"
          className="text-sm text-muted-foreground"
        >
          {!check.ok && check.error ? (
            <span className="font-medium text-destructive">{check.error}</span>
          ) : reasonMissing ? (
            "Choose a reason to continue."
          ) : null}
          {check.resulting !== null ? (
            <span className="block">
              Resulting quantity: <strong>{check.resulting}</strong>
            </span>
          ) : null}
        </p>
      </div>
    </ActionDialog>
  );
}
