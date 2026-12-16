"use client";

import { ActionDialog } from "@/components/admin/action-dialog";
import { importsApi } from "@/lib/admin/api";

/** Retries only the failed rows and the rows released by review. */
export function RetryRecordsAction({ importId }: { importId: number }) {
  return (
    <ActionDialog
      triggerLabel="Retry failed records"
      triggerSize="lg"
      title="Retry the failed records?"
      description="A new import linked to this one will process only the failed rows and the rows you marked as not a duplicate. Rows that already succeeded are not touched."
      confirmLabel="Retry records"
      pendingLabel="Starting…"
      reloadOnCodes={["nothing_to_retry", "import_not_finished"]}
      run={() => importsApi.retryRecords(importId)}
    />
  );
}
