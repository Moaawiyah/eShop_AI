import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import { serializeAuditQuery, type AuditQuery } from "@/lib/admin/audit-query";
import type { Loaded } from "@/lib/admin/load";
import type { AuditList } from "@/lib/api/models";

import { AuditFilters } from "./audit-filters";
import { AuditTable } from "./audit-table";

/** Pure view of the audit page: filters plus the table, empty or error state. */
export function AuditView({
  query,
  result,
  ownOnly = false,
}: {
  query: AuditQuery;
  /** The viewer holds only `audit.read_own`: the server shows their entries alone. */
  ownOnly?: boolean;
  result: Loaded<AuditList>;
}) {
  return (
    <>
      {ownOnly ? (
        <p
          role="note"
          className="mb-4 rounded-xl border bg-muted/40 p-3 text-sm"
        >
          You can see only the audit entries of your own actions, so the actor
          filter is not available.
        </p>
      ) : null}
      <AuditFilters query={query} hideActor={ownOnly} />
      {result.ok ? (
        <>
          <AuditTable events={result.data.items} />
          <Pagination
            page={result.data.pagination.page}
            totalPages={result.data.pagination.total_pages}
            hrefFor={(page) =>
              `/admin/audit?${serializeAuditQuery({ ...query, page })}`
            }
          />
        </>
      ) : (
        <LoadError
          message={result.message}
          correlationId={result.correlationId}
        />
      )}
    </>
  );
}
