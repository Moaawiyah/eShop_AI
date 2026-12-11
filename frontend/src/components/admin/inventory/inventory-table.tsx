import Link from "next/link";

import { TableHead, TableRegion } from "@/components/admin/data-table";
import { EmptyTable } from "@/components/admin/load-error";
import type { StockItem } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { AdjustStockDialog } from "./adjust-stock-dialog";
import { StockStatusBadge } from "./stock-status-badge";
import { ThresholdDialog } from "./threshold-dialog";

const COLUMNS = [
  "Product",
  "On hand",
  "Low-stock threshold",
  "Status",
  "Last movement",
  "Actions",
];

export function InventoryTable({
  items,
  canWrite,
}: {
  items: readonly StockItem[];
  canWrite: boolean;
}) {
  if (items.length === 0) {
    return (
      <EmptyTable
        title="No products match"
        hint="Try another search or the All filter."
      />
    );
  }
  return (
    <TableRegion label="Stock levels">
      <TableHead columns={COLUMNS} />
      <tbody className="divide-y align-top">
        {items.map((item) => (
          <tr key={item.product.id}>
            <th scope="row" className="px-4 py-3 font-medium">
              <span className="break-words">
                {item.product.name ?? "Unnamed product"}
              </span>
              <span className="block font-mono text-xs font-normal text-muted-foreground">
                {item.product.sku}
              </span>
            </th>
            <td className="px-4 py-3 tabular-nums">{item.on_hand}</td>
            <td className="px-4 py-3 tabular-nums">
              {item.low_stock_threshold}
            </td>
            <td className="px-4 py-3">
              <StockStatusBadge status={item.status} />
            </td>
            <td className="px-4 py-3 whitespace-nowrap">
              {item.last_movement_at ? (
                <time dateTime={item.last_movement_at}>
                  {formatDateTime(item.last_movement_at)}
                </time>
              ) : (
                "None yet"
              )}
            </td>
            <td className="px-4 py-3">
              <div className="flex flex-wrap gap-2">
                <Link
                  href={`/admin/inventory/${item.product.id}`}
                  className="inline-flex h-7 items-center rounded-lg border px-2.5 text-[0.8rem] font-medium hover:bg-muted"
                >
                  History
                  <span className="sr-only"> of {item.product.name}</span>
                </Link>
                {canWrite ? (
                  <>
                    <AdjustStockDialog item={item} />
                    <ThresholdDialog item={item} />
                  </>
                ) : null}
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
