import Link from "next/link";

import {
  QuickFilters,
  TableHead,
  TableRegion,
} from "@/components/admin/data-table";
import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import {
  IMPORT_STATUSES,
  IMPORT_STATUS_LABELS,
  serializeImportsQuery,
  type ImportsQuery,
} from "@/lib/admin/imports-query";
import type { Loaded } from "@/lib/admin/load";
import type { ImportList } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { ImportStatusBadge } from "./status-badge";

const BASE = "/admin/imports";

function href(query: ImportsQuery): string {
  const text = serializeImportsQuery(query);
  return text ? `${BASE}?${text}` : BASE;
}

/** The job history: status quick filters, a table, pagination. */
export function ImportsView({
  query,
  result,
}: {
  query: ImportsQuery;
  result: Loaded<ImportList>;
}) {
  const filters = [
    { label: "All", href: BASE, current: query.status === undefined },
    ...IMPORT_STATUSES.map((status) => ({
      label: IMPORT_STATUS_LABELS[status],
      href: href({ status, page: 1 }),
      current: query.status === status,
    })),
  ];
  return (
    <section aria-labelledby="history-title">
      <h2 id="history-title" className="mb-4 text-lg font-semibold">
        Import history
      </h2>
      <QuickFilters label="Filter by status" items={filters} />
      {!result.ok ? (
        <LoadError
          message={result.message}
          correlationId={result.correlationId}
        />
      ) : result.data.items.length === 0 ? (
        <EmptyTable
          title="No imports found"
          hint="Upload a file above, or pick another status."
        />
      ) : (
        <>
          <TableRegion label="Imports, newest first">
            <TableHead
              columns={[
                "Import",
                "File",
                "Status",
                "Created",
                "Updated",
                "Skipped",
                "Failed",
                "Started",
              ]}
            />
            <tbody className="divide-y">
              {result.data.items.map((job) => (
                <tr key={job.id}>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <Link
                      href={`${BASE}/${job.id}`}
                      className="font-medium text-primary underline"
                    >
                      #{job.id}
                      <span className="sr-only"> {job.filename}</span>
                    </Link>
                    {job.retry_of ? (
                      <span className="ml-2 text-xs text-muted-foreground">
                        retry of #{job.retry_of}
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-3 break-all">{job.filename}</td>
                  <td className="px-4 py-3">
                    <ImportStatusBadge status={job.status} />
                  </td>
                  <td className="px-4 py-3">{job.counts.created}</td>
                  <td className="px-4 py-3">{job.counts.updated}</td>
                  <td className="px-4 py-3">{job.counts.skipped}</td>
                  <td className="px-4 py-3">{job.counts.failed}</td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <time dateTime={job.created_at}>
                      {formatDateTime(job.created_at)}
                    </time>
                  </td>
                </tr>
              ))}
            </tbody>
          </TableRegion>
          <Pagination
            page={result.data.pagination.page}
            totalPages={result.data.pagination.total_pages}
            hrefFor={(page) => href({ ...query, page })}
          />
        </>
      )}
    </section>
  );
}
