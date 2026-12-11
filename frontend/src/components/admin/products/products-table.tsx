import Link from "next/link";

import { EmptyTable } from "@/components/admin/load-error";
import type { AdminProductSummary } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { StatusBadge } from "./status-badge";

const HEAD = "px-4 py-3 font-medium";

/** Products of every status. All text is rendered escaped. */
export function ProductsTable({
  products,
  filtered,
}: {
  products: readonly AdminProductSummary[];
  filtered: boolean;
}) {
  if (products.length === 0) {
    return (
      <EmptyTable
        title={filtered ? "No products match" : "No products yet"}
        hint={
          filtered
            ? "Try different filters or clear them."
            : "Create a draft product to get started."
        }
      />
    );
  }
  return (
    <div className="relative overflow-x-auto rounded-2xl border bg-card">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Products</caption>
        <thead className="border-b text-muted-foreground">
          <tr>
            <th scope="col" className={HEAD}>
              Product
            </th>
            <th scope="col" className={HEAD}>
              SKU
            </th>
            <th scope="col" className={HEAD}>
              Category
            </th>
            <th scope="col" className={`${HEAD} text-right`}>
              Price
            </th>
            <th scope="col" className={HEAD}>
              Status
            </th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {products.map((product) => (
            <tr key={product.id}>
              <th scope="row" className="px-4 py-3 font-medium">
                <Link
                  href={`/admin/products/${product.id}`}
                  className="rounded underline-offset-4 hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
                >
                  {product.name}
                </Link>
                <span className="block text-xs font-normal text-muted-foreground">
                  {product.brand}
                </span>
              </th>
              <td className="px-4 py-3 font-mono text-xs">{product.sku}</td>
              <td className="px-4 py-3">{product.category_name}</td>
              <td className="px-4 py-3 text-right tabular-nums">
                {formatUsd(product.price_cents)}
              </td>
              <td className="px-4 py-3">
                <StatusBadge status={product.status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
