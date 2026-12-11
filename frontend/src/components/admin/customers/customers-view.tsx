import { FilterForm } from "@/components/admin/filter-form";
import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import type { Loaded } from "@/lib/admin/load";
import {
  serializeCustomersQuery,
  type CustomersQuery,
} from "@/lib/admin/orders-query";
import type { CustomerList } from "@/lib/api/models";

import { CustomersTable } from "./customers-table";

const BASE = "/admin/customers";

/** Pure view of the masked customer list. */
export function CustomersView({
  query,
  result,
}: {
  query: CustomersQuery;
  result: Loaded<CustomerList>;
}) {
  return (
    <>
      <FilterForm
        label="Customer search"
        basePath={BASE}
        fields={[
          {
            name: "email",
            label: "Exact email address",
            type: "text",
            value: query.email ?? "",
          },
        ]}
      />
      {result.ok ? (
        <>
          <CustomersTable items={result.data.items} />
          <Pagination
            page={result.data.pagination.page}
            totalPages={result.data.pagination.total_pages}
            hrefFor={(page) => {
              const search = serializeCustomersQuery({ ...query, page });
              return search ? `${BASE}?${search}` : BASE;
            }}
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
