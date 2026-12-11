import { FilterForm, type FilterField } from "@/components/admin/filter-form";
import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import {
  MOVEMENT_REASONS,
  serializeMovementsQuery,
  type MovementsQuery,
} from "@/lib/admin/inventory-query";
import type { Loaded } from "@/lib/admin/load";
import type { MovementList } from "@/lib/api/models";

import { MovementsTable } from "./movements-table";

const REASON_OPTIONS = [
  { value: "", label: "Any reason" },
  ...MOVEMENT_REASONS.map((value) => ({
    value,
    label: value.charAt(0).toUpperCase() + value.slice(1),
  })),
];

/**
 * Movement history. With `basePath` of a product (`/admin/inventory/7`) the
 * product filter is fixed; the global view (`/admin/inventory/movements`)
 * can filter by product ID.
 */
export function MovementsView({
  query,
  result,
  basePath,
  perProduct,
}: {
  query: MovementsQuery;
  result: Loaded<MovementList>;
  basePath: string;
  perProduct: boolean;
}) {
  const fields: FilterField[] = [
    ...(perProduct
      ? []
      : [
          {
            name: "product_id",
            label: "Product ID",
            type: "number" as const,
            value: query.productId ? String(query.productId) : "",
          },
        ]),
    {
      name: "reason",
      label: "Reason",
      type: "select",
      value: query.reason ?? "",
      options: REASON_OPTIONS,
    },
    {
      name: "from",
      label: "From (UTC date)",
      type: "date",
      value: query.from ?? "",
    },
    { name: "to", label: "To (UTC date)", type: "date", value: query.to ?? "" },
  ];
  return (
    <>
      <FilterForm
        label="Movement filters"
        basePath={basePath}
        fields={fields}
      />
      {result.ok ? (
        <>
          <MovementsTable items={result.data.items} showProduct={!perProduct} />
          <Pagination
            page={result.data.pagination.page}
            totalPages={result.data.pagination.total_pages}
            hrefFor={(page) => {
              const search = serializeMovementsQuery({
                ...query,
                productId: perProduct ? undefined : query.productId,
                page,
              });
              return search ? `${basePath}?${search}` : basePath;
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
