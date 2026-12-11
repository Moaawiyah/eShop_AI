import { TableHead, TableRegion } from "@/components/admin/data-table";
import type { Analytics, AnalyticsProduct } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

const NUM = "px-4 py-3 text-right tabular-nums";

function ProductTable({
  title,
  rows,
}: {
  title: string;
  rows: AnalyticsProduct[];
}) {
  return (
    <div className="space-y-2">
      <h3 className="text-base font-semibold">{title}</h3>
      <TableRegion label={title}>
        <TableHead columns={["Product", "SKU", "Units", "Revenue"]} />
        <tbody className="divide-y">
          {rows.map((row) => (
            <tr key={row.product_id}>
              <th scope="row" className="px-4 py-3 font-medium">
                {row.name}
              </th>
              <td className="px-4 py-3 font-mono text-xs">{row.sku}</td>
              <td className={NUM}>{row.units}</td>
              <td className={NUM}>{formatUsd(row.revenue_cents)}</td>
            </tr>
          ))}
        </tbody>
      </TableRegion>
    </div>
  );
}

/** Top products by revenue and by units, from the order-line snapshots. */
export function TopProducts({ data }: { data: Analytics }) {
  return (
    <div className="grid gap-6 *:min-w-0 2xl:grid-cols-2">
      <ProductTable
        title="Top products by revenue"
        rows={data.top_products.by_revenue}
      />
      <ProductTable
        title="Top products by units"
        rows={data.top_products.by_units}
      />
    </div>
  );
}

/** Revenue orders per top-level category (subcategories roll up). */
export function CategoryPerformance({ data }: { data: Analytics }) {
  return (
    <div className="space-y-2">
      <h3 className="text-base font-semibold">Category performance</h3>
      <p className="text-sm text-muted-foreground">
        Top-level categories; items are attributed to their current category.
      </p>
      <TableRegion label="Category performance">
        <TableHead columns={["Category", "Orders", "Units", "Revenue"]} />
        <tbody className="divide-y">
          {data.categories.map((row) => (
            <tr key={row.category_id}>
              <th scope="row" className="px-4 py-3 font-medium">
                {row.name}
              </th>
              <td className={NUM}>{row.order_count}</td>
              <td className={NUM}>{row.units}</td>
              <td className={NUM}>{formatUsd(row.revenue_cents)}</td>
            </tr>
          ))}
        </tbody>
      </TableRegion>
    </div>
  );
}
