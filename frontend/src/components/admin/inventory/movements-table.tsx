import { TableHead, TableRegion } from "@/components/admin/data-table";
import { EmptyTable } from "@/components/admin/load-error";
import type { Movement } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

const COLUMNS = ["Time", "Product", "Change", "Reason", "By", "Note"];

function reasonText(movement: Movement): string {
  const base = movement.adjustment_reason ?? movement.reason;
  return base.charAt(0).toUpperCase() + base.slice(1);
}

/** Stock movement rows; notes and names render as text only. */
export function MovementsTable({
  items,
  showProduct,
}: {
  items: readonly Movement[];
  showProduct: boolean;
}) {
  if (items.length === 0) {
    return (
      <EmptyTable
        title="No movements found"
        hint="Try different filters or a wider date range."
      />
    );
  }
  const columns = showProduct
    ? COLUMNS
    : COLUMNS.filter((name) => name !== "Product");
  return (
    <TableRegion label="Stock movements, newest first">
      <TableHead columns={columns} />
      <tbody className="divide-y align-top">
        {items.map((movement) => (
          <tr key={movement.id}>
            <td className="px-4 py-3 whitespace-nowrap">
              <time dateTime={movement.created_at}>
                {formatDateTime(movement.created_at)}
              </time>
            </td>
            {showProduct ? (
              <td className="px-4 py-3 break-words">
                {movement.product.name}
                <span className="block font-mono text-xs text-muted-foreground">
                  {movement.product.sku}
                </span>
              </td>
            ) : null}
            <td className="px-4 py-3 font-medium tabular-nums">
              {movement.delta > 0 ? `+${movement.delta}` : movement.delta}
            </td>
            <td className="px-4 py-3">{reasonText(movement)}</td>
            <td className="px-4 py-3 break-words">
              {movement.actor?.display_name ?? "System"}
            </td>
            <td className="px-4 py-3 break-words">{movement.note ?? ""}</td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
