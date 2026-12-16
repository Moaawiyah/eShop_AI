import Link from "next/link";

import { ImportStatusBadge } from "@/components/admin/imports/status-badge";
import type { Loaded } from "@/lib/admin/load";
import type { ImportList } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

/** How many recent imports the dashboard asks for and shows. */
export const RECENT_IMPORTS_COUNT = 5;

/** The latest import jobs: status, row counts and time, each linking to its detail. */
export function RecentImportsCard({ result }: { result: Loaded<ImportList> }) {
  return (
    <section
      aria-labelledby="imports-heading"
      className="rounded-2xl border bg-card p-5"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="imports-heading" className="text-lg font-semibold">
          Recent imports
        </h2>
        <Link
          href="/admin/imports"
          className="text-sm font-medium text-primary underline-offset-4 hover:underline"
        >
          All imports
        </Link>
      </div>
      {!result.ok ? (
        <div role="alert" className="mt-4 text-sm">
          <p>{result.message}</p>
          {result.correlationId ? (
            <p className="mt-1 text-xs text-muted-foreground">
              Reference:{" "}
              <span className="font-mono">{result.correlationId}</span>
            </p>
          ) : null}
        </div>
      ) : result.data.items.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">No imports yet.</p>
      ) : (
        <ul className="mt-4 divide-y">
          {result.data.items.map((job) => (
            <li key={job.id} className="space-y-1 py-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Link
                  href={`/admin/imports/${job.id}`}
                  className="min-w-0 font-medium break-all text-primary underline-offset-4 hover:underline"
                >
                  {job.filename}
                  <span className="sr-only"> (import #{job.id})</span>
                </Link>
                <ImportStatusBadge status={job.status} />
              </div>
              <p className="text-xs text-muted-foreground tabular-nums">
                {job.counts.created} created, {job.counts.updated} updated,{" "}
                {job.counts.failed} failed
                <span aria-hidden="true"> · </span>
                <time dateTime={job.created_at}>
                  {formatDateTime(job.created_at)}
                </time>
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
