"use client";

import { ActionDialog } from "@/components/admin/action-dialog";
import { priceSyncApi } from "@/lib/admin/api";

/** Run now: requests in one five-minute window share one run. */
export function RunNowAction() {
  return (
    <ActionDialog
      triggerLabel="Run sync now"
      triggerVariant="default"
      triggerSize="lg"
      title="Run the price sync now?"
      description="The simulator proposes new prices. Changes within the threshold apply at once; larger ones are held for your approval. The run takes a few seconds in the background; reload to see it. Repeated requests in the same window share one run."
      confirmLabel="Run sync"
      pendingLabel="Starting…"
      run={() => priceSyncApi.runNow()}
    />
  );
}

export function ApproveAction({
  approvalId,
  label,
  proposed,
}: {
  approvalId: number;
  label: string;
  proposed: string;
}) {
  return (
    <ActionDialog
      triggerLabel={
        <>
          Approve<span className="sr-only"> change for {label}</span>
        </>
      }
      title="Approve this price change?"
      description={`The price of ${label} becomes ${proposed} and is recorded in its price history. This cannot be undone here; a later change needs a new edit.`}
      confirmLabel="Approve change"
      pendingLabel="Approving…"
      reloadOnCodes={["price_changed", "price_approval_not_pending"]}
      run={() => priceSyncApi.approve(approvalId)}
    />
  );
}

export function RejectAction({
  approvalId,
  label,
}: {
  approvalId: number;
  label: string;
}) {
  return (
    <ActionDialog
      triggerLabel={
        <>
          Reject<span className="sr-only"> change for {label}</span>
        </>
      }
      title="Reject this price change?"
      description={`The price of ${label} stays as it is. The proposal is kept in the list as rejected.`}
      confirmLabel="Reject change"
      pendingLabel="Rejecting…"
      destructive
      reloadOnCodes={["price_approval_not_pending"]}
      run={() => priceSyncApi.reject(approvalId)}
    />
  );
}
