import Link from "next/link";

import { TableHead, TableRegion } from "@/components/admin/data-table";
import { ImportStatusBadge } from "@/components/admin/imports/status-badge";
import type { JobDetail } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { DiscardJobAction, RetryJobAction } from "./job-actions";

function Fact({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

function When({ value }: { value: string | null }) {
  return value ? <time dateTime={value}>{formatDateTime(value)}</time> : <>–</>;
}

function JobLinks({ ids }: { ids: readonly number[] }) {
  return ids.map((id) => (
    <Link
      key={id}
      href={`/admin/jobs/${id}`}
      className="mr-2 text-primary underline"
    >
      #{id}
    </Link>
  ));
}

/** Redacted JSON as plain text in a labelled, scrollable, focusable region. */
function Json({ label, value }: { label: string; value: unknown }) {
  return (
    <pre
      tabIndex={0}
      aria-label={label}
      className="max-h-72 overflow-auto rounded-xl border bg-muted/40 p-3 text-xs"
    >
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

/** One job: state, linked jobs, attempt history, redacted error and payload. */
export function JobDetailView({
  job,
  canWrite,
}: {
  job: JobDetail;
  canWrite: boolean;
}) {
  return (
    <div className="space-y-8">
      <section aria-labelledby="summary-title" className="space-y-4">
        <h2 id="summary-title" className="sr-only">
          Summary
        </h2>
        <div className="flex flex-wrap items-center gap-3">
          <ImportStatusBadge status={job.status} />
          {job.discarded_at ? (
            <span className="text-sm text-muted-foreground">Discarded</span>
          ) : job.in_dead_letter_queue ? (
            <span className="text-sm font-medium">In dead-letter queue</span>
          ) : null}
          {canWrite && job.can_retry ? <RetryJobAction jobId={job.id} /> : null}
          {canWrite && job.can_discard ? (
            <DiscardJobAction jobId={job.id} />
          ) : null}
        </div>
        <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-3 lg:grid-cols-4">
          <Fact label="Type">{job.job_type}</Fact>
          <Fact label="Attempts">
            {job.attempts} of {job.max_attempts}
          </Fact>
          <Fact label="Queued">
            <When value={job.created_at} />
          </Fact>
          <Fact label="Started">
            <When value={job.started_at} />
          </Fact>
          <Fact label="Finished">
            <When value={job.finished_at} />
          </Fact>
          <Fact label="Dead-lettered">
            <When value={job.dead_lettered_at} />
          </Fact>
          <Fact label="Discarded">
            <When value={job.discarded_at} />
          </Fact>
          <Fact label="Requested by">
            {job.actor_id === null ? "System" : `User ${job.actor_id}`}
          </Fact>
          <Fact label="Correlation ID">
            <span className="font-mono text-xs">
              {job.correlation_id ?? "–"}
            </span>
          </Fact>
          {job.retry_of ? (
            <Fact label="Retry of">
              <JobLinks ids={[job.retry_of]} />
            </Fact>
          ) : null}
          {job.retried_by.length > 0 ? (
            <Fact label="Retried by">
              <JobLinks ids={job.retried_by} />
            </Fact>
          ) : null}
          {job.import_id !== null ? (
            <Fact label="Import">
              <Link
                href={`/admin/imports/${job.import_id}`}
                className="text-primary underline"
              >
                Open import #{job.import_id}
              </Link>
            </Fact>
          ) : null}
        </dl>
        {job.last_error ? (
          <p role="note" className="rounded-xl border p-3 text-sm break-words">
            Last error: {job.last_error}
          </p>
        ) : null}
      </section>
      <section aria-labelledby="attempts-title">
        <h2 id="attempts-title" className="mb-3 text-lg font-semibold">
          Attempts ({job.attempt_history.length} of {job.max_attempts})
        </h2>
        {job.attempt_history.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            This job has not run yet.
          </p>
        ) : (
          <TableRegion label="Attempts of this job">
            <TableHead
              columns={["Attempt", "Outcome", "Worker", "Started", "Error"]}
            />
            <tbody className="divide-y align-top">
              {job.attempt_history.map((attempt) => (
                <tr key={attempt.attempt_number}>
                  <td className="px-4 py-3">{attempt.attempt_number}</td>
                  <td className="px-4 py-3">{attempt.outcome}</td>
                  <td className="px-4 py-3 break-all">{attempt.worker_id}</td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <When value={attempt.started_at} />
                  </td>
                  <td className="px-4 py-3 break-words">
                    {attempt.error ?? "–"}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableRegion>
        )}
      </section>
      <section aria-labelledby="payload-title" className="space-y-3">
        <h2 id="payload-title" className="text-lg font-semibold">
          Input and result
        </h2>
        <p className="text-sm text-muted-foreground">
          Secret-looking values are hidden. Jobs refer to records by ID.
        </p>
        <Json label="Job payload" value={job.payload} />
        {job.result ? <Json label="Job result" value={job.result} /> : null}
      </section>
    </div>
  );
}
