import Link from "next/link";

import { formatDateTime } from "@/lib/commerce/order-status";
import { countryName } from "@/lib/commerce/address";
import { formatUsd } from "@/lib/format/money";
import type { CustomerDetail } from "@/lib/api/models";

import { ActiveBadge } from "./active-badge";
import { CustomerStatusAction } from "./customer-status-action";

/** Pure view of one customer; addresses omit street lines and recipient. */
export function CustomerDetailView({
  customer,
  canWrite,
}: {
  customer: CustomerDetail;
  canWrite: boolean;
}) {
  return (
    <div className="space-y-6">
      <div>
        <Link
          href="/admin/customers"
          className="text-sm font-medium text-primary underline underline-offset-4"
        >
          All customers
        </Link>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <h1 className="text-title font-semibold break-words">
            {customer.display_name}
          </h1>
          <ActiveBadge active={customer.is_active} />
        </div>
      </div>
      {canWrite ? (
        <CustomerStatusAction
          userId={customer.id}
          isActive={customer.is_active}
          displayName={customer.display_name}
        />
      ) : null}
      {customer.is_staff ? (
        <p className="text-sm text-muted-foreground">
          This is a back-office account.
        </p>
      ) : null}
      <dl className="grid gap-3 rounded-2xl border bg-card p-5 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-muted-foreground">Email</dt>
          <dd className="break-all">{customer.email}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Joined</dt>
          <dd>{formatDateTime(customer.created_at)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Orders</dt>
          <dd className="tabular-nums">{customer.order_count}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Total spent</dt>
          <dd className="tabular-nums">
            {formatUsd(customer.total_spent_cents)}
          </dd>
        </div>
      </dl>
      <section aria-labelledby="addresses-heading">
        <h2 id="addresses-heading" className="text-lg font-semibold">
          Addresses
        </h2>
        {customer.addresses.length === 0 ? (
          <p className="mt-2 text-sm text-muted-foreground">
            No saved addresses.
          </p>
        ) : (
          <ul className="mt-2 grid gap-3 sm:grid-cols-2">
            {customer.addresses.map((address) => (
              <li
                key={address.id}
                className="rounded-2xl border bg-card p-4 text-sm"
              >
                {address.city}
                {address.region ? `, ${address.region}` : ""}{" "}
                {address.postal_code}
                <span className="block">
                  {countryName(address.country_code)}
                </span>
                {address.is_default ? (
                  <span className="text-xs text-muted-foreground">Default</span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
