import Link from "next/link";

import { TableHead, TableRegion } from "@/components/admin/data-table";
import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import type { Loaded } from "@/lib/admin/load";
import type {
  DuplicateList,
  ImportDetail,
  ImportErrorList,
} from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { DuplicateReview } from "./duplicate-review";
import { IssuesTable } from "./dry-run-report";
import { RetryAction } from "./retry-action";
import { RetryRecordsAction } from "./retry-records-action";
import { ImportStatusBadge } from "./status-badge";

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

/** One import: state, counts, attempts, and its row errors. */
export function ImportDetailView({
  job,
  errors,
  duplicates,
  canWrite,
}: {
  job: ImportDetail;
  errors: Loaded<ImportErrorList>;
  duplicates: Loaded<DuplicateList>;
  canWrite: boolean;
}) {
  const base = `/admin/imports/${job.id}`;
  const finished = ["succeeded", "partially_succeeded", "failed"].includes(
    job.status,
  );
  const released = duplicates.ok ? duplicates.data.releasable : 0;
  const failedLeft = job.counts.failed > 0 && job.retried_by.length === 0;
  return (
    <div className="space-y-8">
      <section aria-labelledby="summary-title" className="space-y-4">
        <h2 id="summary-title" className="sr-only">
          Summary
        </h2>
        <div className="flex flex-wrap items-center gap-3">
          <ImportStatusBadge status={job.status} />
          {canWrite && job.can_retry ? <RetryAction importId={job.id} /> : null}
          {canWrite && finished && (failedLeft || released > 0) ? (
            <RetryRecordsAction importId={job.id} />
          ) : null}
        </div>
        <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-3 lg:grid-cols-4">
          <Fact label="File">{job.filename}</Fact>
          <Fact label="Source">{job.source}</Fact>
          <Fact label="Rows">{job.total_rows ?? "–"}</Fact>
          <Fact label="Created">{job.counts.created}</Fact>
          <Fact label="Updated">{job.counts.updated}</Fact>
          <Fact label="Skipped">{job.counts.skipped}</Fact>
          <Fact label="Failed">{job.counts.failed}</Fact>
          <Fact label="Queued">
            <When value={job.created_at} />
          </Fact>
          <Fact label="Started">
            <When value={job.started_at} />
          </Fact>
          <Fact label="Finished">
            <When value={job.finished_at} />
          </Fact>
          {job.retry_of ? (
            <Fact label="Retry of">
              <Link
                href={`/admin/imports/${job.retry_of}`}
                className="text-primary underline"
              >
                #{job.retry_of}
              </Link>
            </Fact>
          ) : null}
          {job.retried_by.length > 0 ? (
            <Fact label="Retried by">
              {job.retried_by.map((id) => (
                <Link
                  key={id}
                  href={`/admin/imports/${id}`}
                  className="mr-2 text-primary underline"
                >
                  #{id}
                </Link>
              ))}
            </Fact>
          ) : null}
        </dl>
        {job.last_error ? (
          <p role="note" className="rounded-xl border p-3 text-sm break-words">
            Last error: {job.last_error}
          </p>
        ) : null}
      </section>
      {job.attempts.length > 0 ? (
        <section aria-labelledby="attempts-title">
          <h2 id="attempts-title" className="mb-3 text-lg font-semibold">
            Attempts ({job.attempts.length} of {job.max_attempts})
          </h2>
          <TableRegion label="Attempts of this import">
            <TableHead columns={["Attempt", "Outcome", "Started", "Error"]} />
            <tbody className="divide-y align-top">
              {job.attempts.map((attempt) => (
                <tr key={attempt.attempt_number}>
                  <td className="px-4 py-3">{attempt.attempt_number}</td>
                  <td className="px-4 py-3">{attempt.outcome}</td>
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
        </section>
      ) : null}
      <section aria-labelledby="duplicates-title">
        <h2 id="duplicates-title" className="mb-3 text-lg font-semibold">
          Probable duplicates
        </h2>
        <DuplicateReview
          importId={job.id}
          duplicates={duplicates}
          canWrite={canWrite}
          hrefFor={(page) => `${base}?dpage=${page}#duplicates-title`}
        />
      </section>
      <section aria-labelledby="errors-title">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 id="errors-title" className="text-lg font-semibold">
            Row errors and duplicates
          </h2>
          <a
            href={`/api/v1/admin/imports/${job.id}/errors.csv`}
            download
            className="text-sm font-medium text-primary underline"
          >
            Download as CSV
          </a>
        </div>
        {!errors.ok ? (
          <LoadError
            message={errors.message}
            correlationId={errors.correlationId}
          />
        ) : errors.data.items.length === 0 ? (
          <EmptyTable
            title="No row errors"
            hint="Every row was written or unchanged."
          />
        ) : (
          <>
            <IssuesTable issues={errors.data.items} label="Row errors" />
            <Pagination
              page={errors.data.pagination.page}
              totalPages={errors.data.pagination.total_pages}
              hrefFor={(page) => `${base}?page=${page}`}
            />
          </>
        )}
      </section>
    </div>
  );
}
