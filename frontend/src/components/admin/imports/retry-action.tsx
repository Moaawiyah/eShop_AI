"use client";

import { ActionDialog } from "@/components/admin/action-dialog";
import { importsApi } from "@/lib/admin/api";

/** Retry creates a new attempt linked to this import; the file is read again. */
export function RetryAction({ importId }: { importId: number }) {
  return (
    <ActionDialog
      triggerLabel="Retry import"
      triggerSize="lg"
      title="Retry this import?"
      description="A new import linked to this one will run the same file again. Rows that already succeeded stay unchanged; failed rows are tried again."
      confirmLabel="Retry import"
      pendingLabel="Starting…"
      run={() => importsApi.retry(importId)}
    />
  );
}
