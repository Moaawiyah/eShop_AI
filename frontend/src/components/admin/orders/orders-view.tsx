import { QuickFilters } from "@/components/admin/data-table";
import { FilterForm } from "@/components/admin/filter-form";
import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import type { Loaded } from "@/lib/admin/load";
import {
  ORDER_STATUSES,
  serializeOrdersQuery,
  type OrdersQuery,
} from "@/lib/admin/orders-query";
import type { AdminOrderList } from "@/lib/api/models";
import { ORDER_STATUS } from "@/lib/commerce/order-status";

import { OrdersTable } from "./orders-table";

const BASE = "/admin/orders";

const STATUS_OPTIONS = [
  { value: "", label: "Any status" },
  ...ORDER_STATUSES.map((value) => ({
    value,
    label: ORDER_STATUS[value].label,
  })),
];

function href(query: OrdersQuery): string {
  const search = serializeOrdersQuery(query);
  return search ? `${BASE}?${search}` : BASE;
}

/** Pure view of the orders list: filters, table, empty or error state. */
export function OrdersView({
  query,
  result,
}: {
  query: OrdersQuery;
  result: Loaded<AdminOrderList>;
}) {
  return (
    <>
      <QuickFilters
        label="Quick order filters"
        items={[
          {
            label: "All orders",
            href: href({ ...query, status: undefined, page: 1 }),
            current: query.status === undefined,
          },
          {
            label: "Paid",
            href: href({ ...query, status: "paid", page: 1 }),
            current: query.status === "paid",
          },
        ]}
      />
      <FilterForm
        label="Order filters"
        basePath={BASE}
        fields={[
          {
            name: "q",
            label: "Order number (3+ characters) or exact email",
            type: "text",
            value: query.q ?? "",
          },
          {
            name: "status",
            label: "Status",
            type: "select",
            value: query.status ?? "",
            options: STATUS_OPTIONS,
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
      {result.ok ? (
        <>
          <OrdersTable items={result.data.items} />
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
