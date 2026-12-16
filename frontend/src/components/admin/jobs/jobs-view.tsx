import Link from "next/link";

import {
  QuickFilters,
  TableHead,
  TableRegion,
} from "@/components/admin/data-table";
import { FilterForm } from "@/components/admin/filter-form";
import { ImportStatusBadge } from "@/components/admin/imports/status-badge";
import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import {
  JOB_STATUSES,
  JOB_STATUS_LABELS,
  serializeJobsQuery,
  type JobsQuery,
} from "@/lib/admin/jobs-query";
import type { Loaded } from "@/lib/admin/load";
import type { Job, JobList } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

export const JOBS_BASE = "/admin/jobs";
export const DEAD_LETTER_BASE = "/admin/jobs/dead-letter";

function jobsHref(query: JobsQuery): string {
  const text = serializeJobsQuery(query);
  return text ? `${JOBS_BASE}?${text}` : JOBS_BASE;
}

/** Where the job is in its life: the queue state, dead-lettered or discarded. */
export function QueueNote({ job }: { job: Job }) {
  if (job.discarded_at) {
    return <span className="text-xs text-muted-foreground">Discarded</span>;
  }
  if (job.in_dead_letter_queue) {
    return <span className="text-xs font-medium">In dead-letter queue</span>;
  }
  return null;
}

/** Job rows: shared by the history and the dead-letter queue. */
export function JobsTable({ jobs, label }: { jobs: Job[]; label: string }) {
  return (
    <TableRegion label={label}>
      <TableHead
        columns={["Job", "Type", "Status", "Attempts", "Created", "Last error"]}
      />
      <tbody className="divide-y align-top">
        {jobs.map((job) => (
          <tr key={job.id}>
            <td className="px-4 py-3 whitespace-nowrap">
              <Link
                href={`${JOBS_BASE}/${job.id}`}
                className="font-medium text-primary underline"
              >
                #{job.id}
                <span className="sr-only"> {job.job_type}</span>
              </Link>
              {job.retry_of ? (
                <span className="ml-2 text-xs text-muted-foreground">
                  retry of #{job.retry_of}
                </span>
              ) : null}
            </td>
            <td className="px-4 py-3 whitespace-nowrap" data-testid="job-type">
              {job.job_type}
            </td>
            <td className="space-y-1 px-4 py-3">
              <ImportStatusBadge status={job.status} />
              <div>
                <QueueNote job={job} />
              </div>
            </td>
            <td className="px-4 py-3 whitespace-nowrap">
              {job.attempts} of {job.max_attempts}
            </td>
            <td className="px-4 py-3 whitespace-nowrap">
              <time dateTime={job.created_at}>
                {formatDateTime(job.created_at)}
              </time>
            </td>
            <td className="max-w-xs px-4 py-3 break-words">
              {job.last_error ?? "–"}
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}

/** The job history: filters in the URL, a table, pagination. */
export function JobsView({
  query,
  result,
}: {
  query: JobsQuery;
  result: Loaded<JobList>;
}) {
  const quick = [
    { label: "All", href: JOBS_BASE, current: !query.status },
    ...JOB_STATUSES.map((status) => ({
      label: JOB_STATUS_LABELS[status],
      href: jobsHref({ ...query, status, page: 1 }),
      current: query.status === status,
    })),
  ];
  return (
    <section aria-labelledby="jobs-title">
      <h2 id="jobs-title" className="mb-4 text-lg font-semibold">
        Job history
      </h2>
      <QuickFilters label="Filter by status" items={quick} />
      <FilterForm
        label="Job filters"
        basePath={JOBS_BASE}
        extra={query.status ? { status: query.status } : undefined}
        fields={[
          {
            name: "job_type",
            label: "Job type",
            type: "text",
            value: query.jobType ?? "",
          },
          {
            name: "from",
            label: "From (UTC date)",
            type: "date",
            value: query.from ?? "",
          },
          {
            name: "to",
            label: "To (UTC date)",
            type: "date",
            value: query.to ?? "",
          },
        ]}
      />
      {!result.ok ? (
        <LoadError
          message={result.message}
          correlationId={result.correlationId}
        />
      ) : result.data.items.length === 0 ? (
        <EmptyTable
          title="No jobs found"
          hint="No job matches these filters. Clear them or pick another status."
        />
      ) : (
        <>
          <JobsTable
            jobs={result.data.items}
            label="Background jobs, newest first"
          />
          <Pagination
            page={result.data.pagination.page}
            totalPages={result.data.pagination.total_pages}
            hrefFor={(page) => jobsHref({ ...query, page })}
          />
        </>
      )}
    </section>
  );
}

/** The dead-letter queue: jobs that ran out of attempts and were not discarded. */
export function DeadLetterView({ result }: { result: Loaded<JobList> }) {
  if (!result.ok) {
    return (
      <LoadError
        message={result.message}
        correlationId={result.correlationId}
      />
    );
  }
  if (result.data.items.length === 0) {
    return (
      <EmptyTable
        title="The dead-letter queue is empty"
        hint="Jobs that fail for good appear here, where you can retry or discard them."
      />
    );
  }
  return (
    <>
      <JobsTable
        jobs={result.data.items}
        label="Dead-letter queue, newest first"
      />
      <Pagination
        page={result.data.pagination.page}
        totalPages={result.data.pagination.total_pages}
        hrefFor={(page) =>
          page > 1 ? `${DEAD_LETTER_BASE}?page=${page}` : DEAD_LETTER_BASE
        }
      />
    </>
  );
}
