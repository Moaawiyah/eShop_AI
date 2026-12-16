import Link from "next/link";

import {
  QuickFilters,
  TableHead,
  TableRegion,
} from "@/components/admin/data-table";
import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import { Badge } from "@/components/ui/badge";
import type { Loaded } from "@/lib/admin/load";
import {
  APPROVAL_STATUSES,
  APPROVAL_STATUS_LABELS,
  serializePriceSyncQuery,
  type PriceSyncQuery,
} from "@/lib/admin/price-sync-query";
import type { PriceApproval, PriceApprovalList } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";
import { formatUsd } from "@/lib/format/money";

import { ApproveAction, RejectAction } from "./run-actions";

const BASE = "/admin/price-sync";

function href(query: PriceSyncQuery): string {
  return `${BASE}?${serializePriceSyncQuery(query)}`;
}

function productLabel(row: PriceApproval): string {
  return row.product_name ?? row.product_sku ?? `product ${row.product_id}`;
}

function percent(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function Actions({ row, canWrite }: { row: PriceApproval; canWrite: boolean }) {
  const history = (
    <Link
      href={`/admin/price-history?product_id=${row.product_id}`}
      aria-label={`Price history of ${productLabel(row)}`}
      className="text-primary underline"
    >
      History
    </Link>
  );
  if (row.status !== "pending" || !canWrite) {
    return <div className="flex gap-3">{history}</div>;
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <ApproveAction
        approvalId={row.id}
        label={productLabel(row)}
        proposed={formatUsd(row.proposed_cents)}
      />
      <RejectAction approvalId={row.id} label={productLabel(row)} />
      {history}
    </div>
  );
}

/** Price changes above the threshold: held until approved or rejected. */
export function HeldChanges({
  query,
  result,
  canWrite,
}: {
  query: PriceSyncQuery;
  result: Loaded<PriceApprovalList>;
  canWrite: boolean;
}) {
  const filters = [
    ...APPROVAL_STATUSES.map((status) => ({
      label: APPROVAL_STATUS_LABELS[status],
      href: href({ status, page: 1 }),
      current: query.status === status,
    })),
    {
      label: "All",
      href: href({ status: undefined, page: 1 }),
      current: query.status === undefined,
    },
  ];
  return (
    <section aria-labelledby="held-title">
      <h2 id="held-title" className="mb-2 text-lg font-semibold">
        Price changes
      </h2>
      <p className="mb-4 text-sm text-muted-foreground">
        A held change does not touch the price until you approve it. All prices
        here are simulated, not market data.
      </p>
      <QuickFilters label="Filter by decision" items={filters} />
      {!result.ok ? (
        <LoadError
          message={result.message}
          correlationId={result.correlationId}
        />
      ) : result.data.items.length === 0 ? (
        <EmptyTable
          title="No price changes found"
          hint="Run a sync, or pick another filter."
        />
      ) : (
        <>
          <TableRegion label="Price changes, newest first">
            <TableHead
              columns={[
                "Product",
                "Current",
                "Proposed",
                "Change",
                "State",
                "Proposed at",
                "Actions",
              ]}
            />
            <tbody className="divide-y">
              {result.data.items.map((row) => (
                <tr key={row.id}>
                  <td className="px-4 py-3">
                    <span className="font-medium">{productLabel(row)}</span>
                    {row.product_sku ? (
                      <span className="block text-xs text-muted-foreground">
                        {row.product_sku}
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-3">{formatUsd(row.old_cents)}</td>
                  <td className="px-4 py-3">
                    {formatUsd(row.proposed_cents)}{" "}
                    {row.simulated ? (
                      <Badge variant="warning">Simulated</Badge>
                    ) : null}
                  </td>
                  <td className="px-4 py-3">{percent(row.change_pct)}</td>
                  <td className="px-4 py-3">
                    <Badge
                      variant={row.status === "approved" ? "success" : "muted"}
                    >
                      {APPROVAL_STATUS_LABELS[row.status]}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <time dateTime={row.created_at}>
                      {formatDateTime(row.created_at)}
                    </time>
                  </td>
                  <td className="px-4 py-3">
                    <Actions row={row} canWrite={canWrite} />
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
