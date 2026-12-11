import { FilterForm } from "@/components/admin/filter-form";
import { QuickFilters } from "@/components/admin/data-table";
import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import {
  serializeInventoryQuery,
  type InventoryQuery,
  type StockView,
} from "@/lib/admin/inventory-query";
import type { Loaded } from "@/lib/admin/load";
import type { StockList } from "@/lib/api/models";

import { InventoryTable } from "./inventory-table";

const BASE = "/admin/inventory";

const VIEWS: readonly { value: StockView; label: string }[] = [
  { value: "attention", label: "Needs attention (low or out)" },
  { value: "low_stock", label: "Low stock" },
  { value: "out_of_stock", label: "Out of stock" },
  { value: "in_stock", label: "In stock" },
  { value: "all", label: "All products" },
];

function href(query: InventoryQuery): string {
  const search = serializeInventoryQuery(query);
  return search ? `${BASE}?${search}` : BASE;
}

/** Pure view of the inventory page: filters, table, empty or error state. */
export function InventoryView({
  query,
  result,
  canWrite,
}: {
  query: InventoryQuery;
  result: Loaded<StockList>;
  canWrite: boolean;
}) {
  return (
    <>
      <QuickFilters
        label="Quick stock filters"
        items={[
          {
            label: "Needs attention",
            href: href({ ...query, status: "attention", page: 1 }),
            current: query.status === "attention",
          },
          {
            label: "All products",
            href: href({ ...query, status: "all", page: 1 }),
            current: query.status === "all",
          },
        ]}
      />
      <FilterForm
        label="Inventory filters"
        basePath={BASE}
        fields={[
          {
            name: "q",
            label: "Name or SKU",
            type: "text",
            value: query.q ?? "",
          },
          {
            name: "status",
            label: "Stock status",
            type: "select",
            value: query.status,
            options: VIEWS,
          },
        ]}
      />
      {result.ok ? (
        <>
          <InventoryTable items={result.data.items} canWrite={canWrite} />
          <Pagination
            page={result.data.pagination.page}
            totalPages={result.data.pagination.total_pages}
            hrefFor={(page) => href({ ...query, page })}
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
