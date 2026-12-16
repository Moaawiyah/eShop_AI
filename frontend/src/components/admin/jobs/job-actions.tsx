"use client";

import { ActionDialog } from "@/components/admin/action-dialog";
import { jobsApi } from "@/lib/admin/api";

const STALE = ["job_not_retryable", "job_not_discardable", "job_not_found"];

/** Retry creates a new job linked to this one; this one stays in the history. */
export function RetryJobAction({ jobId }: { jobId: number }) {
  return (
    <ActionDialog
      triggerLabel="Retry job"
      triggerSize="lg"
      title="Retry this job?"
      description="A new job linked to this one will run with the same input. This job stays in the history. The retry is recorded in the audit log."
      confirmLabel="Retry job"
      pendingLabel="Starting…"
      reloadOnCodes={STALE}
      run={() => jobsApi.retry(jobId)}
    />
  );
}

/** Discard removes the job from the dead-letter queue; the record is kept. */
export function DiscardJobAction({ jobId }: { jobId: number }) {
  return (
    <ActionDialog
      triggerLabel="Discard job"
      triggerSize="lg"
      title="Discard this job?"
      description="The job leaves the dead-letter queue and can no longer be retried. Its record and attempt history are kept. The discard is recorded in the audit log."
      confirmLabel="Discard job"
      pendingLabel="Discarding…"
      destructive
      reloadOnCodes={STALE}
      run={() => jobsApi.discard(jobId)}
    />
  );
}
