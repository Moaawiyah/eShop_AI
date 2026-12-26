import Link from "next/link";
import { FlaskConicalIcon } from "lucide-react";

import { TableHead, TableRegion } from "@/components/admin/data-table";
import { FilterForm } from "@/components/admin/filter-form";
import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { Badge } from "@/components/ui/badge";
import { Pagination } from "@/components/catalog/listing/pagination";
import {
  serializePriceHistoryQuery,
  type PriceHistoryQuery,
} from "@/lib/admin/jobs-query";
import type { Loaded } from "@/lib/admin/load";
import type { PriceHistoryList } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";
import { formatUsd } from "@/lib/format/money";

const BASE = "/admin/price-history";

function href(query: PriceHistoryQuery): string {
  const text = serializePriceHistoryQuery(query);
  return text ? `${BASE}?${text}` : BASE;
}

const SIMULATED_OPTIONS = [
  { value: "", label: "All prices" },
  { value: "true", label: "Simulated only" },
  { value: "false", label: "Not simulated" },
] as const;

/** Price changes: filters in the URL, a table with simulated prices labelled. */
export function PriceHistoryView({
  query,
  result,
}: {
  query: PriceHistoryQuery;
  result: Loaded<PriceHistoryList>;
}) {
  return (
    <section aria-labelledby="price-history-title">
      <h2 id="price-history-title" className="mb-2 text-lg font-semibold">
        Price changes
      </h2>
      <p role="note" className="mb-4 text-sm text-muted-foreground">
        Prices marked Simulated are demo data from the price simulator. They are
        not market prices and are never shown to customers as such.
      </p>
      <FilterForm
        label="Price history filters"
        basePath={BASE}
        fields={[
          {
            name: "product_id",
            label: "Product ID",
            type: "number",
            value: query.productId?.toString() ?? "",
          },
          {
            name: "source",
            label: "Source",
            type: "text",
            value: query.source ?? "",
          },
          {
            name: "simulated",
            label: "Simulated",
            type: "select",
            value: query.simulated === undefined ? "" : String(query.simulated),
            options: SIMULATED_OPTIONS,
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
          title="No price changes found"
          hint="No price change matches these filters. Clear them or widen the dates."
        />
      ) : (
        <>
          <TableRegion label="Price changes, newest first">
            <TableHead
              columns={[
                "Changed",
                "Product",
                "Old price",
                "New price",
                "Source",
              ]}
            />
            <tbody className="divide-y align-top">
              {result.data.items.map((change) => (
                <tr key={change.id}>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <time dateTime={change.changed_at}>
                      {formatDateTime(change.changed_at)}
                    </time>
                  </td>
                  <td className="px-4 py-3 break-words">
                    <Link
                      href={`/admin/products/${change.product_id}`}
                      className="inline-block min-h-6 py-0.5 font-medium text-primary underline"
                    >
                      {change.product_name}
                    </Link>
                    <div className="text-xs text-muted-foreground">
                      {change.sku} ·{" "}
                      <Link
                        href={href({ productId: change.product_id, page: 1 })}
                        className="inline-block min-h-6 py-0.5 underline"
                      >
                        Only this product
                      </Link>
                    </div>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {formatUsd(change.old_price_cents)}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {formatUsd(change.new_price_cents)}
                  </td>
                  <td className="px-4 py-3">
                    <span className="break-all">{change.source}</span>
                    {change.simulated ? (
                      <div className="mt-1">
                        <Badge variant="warning">
                          <FlaskConicalIcon aria-hidden="true" />
                          Simulated
                        </Badge>
                      </div>
                    ) : null}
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
