import Link from "next/link";

import { TableHead, TableRegion } from "@/components/admin/data-table";
import { EmptyTable } from "@/components/admin/load-error";
import type { CustomerSummary } from "@/lib/api/models";
import { formatDate } from "@/lib/commerce/order-status";

import { ActiveBadge } from "./active-badge";

const COLUMNS = ["Customer", "Email", "Status", "Joined"];

/** Shows exactly the masked values the API returns; nothing is unmasked. */
export function CustomersTable({
  items,
}: {
  items: readonly CustomerSummary[];
}) {
  if (items.length === 0) {
    return (
      <EmptyTable
        title="No customers found"
        hint="Search needs the exact email address of the customer."
      />
    );
  }
  return (
    <TableRegion label="Customers (masked)">
      <TableHead columns={COLUMNS} />
      <tbody className="divide-y">
        {items.map((customer) => (
          <tr key={customer.id}>
            <th scope="row" className="px-4 py-3 font-medium">
              <Link
                href={`/admin/customers/${customer.id}`}
                className="text-primary underline underline-offset-4"
              >
                {customer.masked_name}
              </Link>
            </th>
            <td className="px-4 py-3 font-mono break-all">
              {customer.masked_email}
            </td>
            <td className="px-4 py-3">
              <ActiveBadge active={customer.is_active} />
            </td>
            <td className="px-4 py-3 whitespace-nowrap">
              {formatDate(customer.created_at)}
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
