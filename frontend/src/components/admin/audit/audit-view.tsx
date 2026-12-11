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
}: {
  query: AuditQuery;
  result: Loaded<AuditList>;
}) {
  return (
    <>
      <AuditFilters query={query} />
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
