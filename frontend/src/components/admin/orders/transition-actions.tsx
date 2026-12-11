"use client";

import { useState } from "react";

import { ActionDialog } from "@/components/admin/action-dialog";
import { Input } from "@/components/ui/input";
import { ordersApi } from "@/lib/admin/api";
import {
  NOTE_MAX,
  offeredTransitions,
  TRANSITION_ACTIONS,
} from "@/lib/admin/transitions";
import type { AdminOrderDetail } from "@/lib/api/models";

type Status = AdminOrderDetail["allowed_transitions"][number];

function TransitionAction({
  orderNumber,
  status,
}: {
  orderNumber: string;
  status: Status;
}) {
  const action = TRANSITION_ACTIONS[status];
  const [note, setNote] = useState("");
  if (!action) return null;
  const id = `note-${status}`;
  return (
    <ActionDialog
      triggerLabel={action.button}
      triggerVariant={action.destructive ? "destructive" : "default"}
      triggerSize="lg"
      title={action.title}
      description={`Order ${orderNumber} will change status. The customer sees the new status and your note on the timeline.`}
      confirmLabel={action.confirm}
      pendingLabel="Saving…"
      cancelLabel="Keep as is"
      destructive={action.destructive}
      reloadOnCodes={["invalid_transition", "order_not_found"]}
      run={() => ordersApi.transition(orderNumber, status, note.trim())}
      onClosed={() => setNote("")}
    >
      <div className="space-y-1.5">
        <label htmlFor={id} className="text-sm font-medium">
          Note (optional, shown on the timeline)
        </label>
        <Input
          id={id}
          type="text"
          maxLength={NOTE_MAX}
          autoComplete="off"
          value={note}
          onChange={(event) =>
            setNote(event.target.value.replace(/[\r\n]/g, " "))
          }
        />
        <p className="text-xs text-muted-foreground">
          {note.length} of {NOTE_MAX} characters, one line.
        </p>
      </div>
    </ActionDialog>
  );
}

/** Buttons come only from the order's `allowed_transitions`. */
export function TransitionActions({ order }: { order: AdminOrderDetail }) {
  const offered = offeredTransitions(order.allowed_transitions);
  if (offered.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No status changes are available for this order.
      </p>
    );
  }
  return (
    <div
      role="group"
      aria-label="Order actions"
      className="flex flex-wrap gap-2"
    >
      {offered.map((status) => (
        <TransitionAction
          key={status}
          orderNumber={order.order_number}
          status={status}
        />
      ))}
    </div>
  );
}
