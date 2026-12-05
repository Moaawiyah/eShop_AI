import Link from "next/link";

import { EmptyState } from "@/components/cart/empty-state";
import type { OrderList } from "@/lib/api/models";
import { formatDate } from "@/lib/commerce/order-status";
import { formatUsd } from "@/lib/format/money";

import { StatusBadge } from "./order-parts";

function Pager({ page, pages }: { page: number; pages: number }) {
  if (pages <= 1) return null;
  const href = (n: number) => `/account/orders?page=${n}`;
  const link =
    "rounded-lg border px-3 py-1.5 text-sm font-medium hover:bg-muted";
  return (
    <nav
      aria-label="Order list pages"
      className="mt-6 flex items-center justify-between gap-3"
    >
      {page > 1 ? (
        <Link href={href(page - 1)} rel="prev" className={link}>
          Previous
        </Link>
      ) : (
        <span aria-hidden="true" />
      )}
      <p className="text-sm text-muted-foreground">
        Page {page} of {pages}
      </p>
      {page < pages ? (
        <Link href={href(page + 1)} rel="next" className={link}>
          Next
        </Link>
      ) : (
        <span aria-hidden="true" />
      )}
    </nav>
  );
}

export function OrderListView({ orders }: { orders: OrderList }) {
  if (orders.items.length === 0) {
    return (
      <EmptyState title="No orders yet">
        When you place an order it will appear here.
      </EmptyState>
    );
  }
  const { page, total_pages } = orders.pagination;
  return (
    <>
      <ul className="divide-y rounded-2xl border bg-card" aria-label="Orders">
        {orders.items.map((order) => (
          <li
            key={order.order_number}
            className="flex flex-wrap items-center gap-x-6 gap-y-2 p-4"
          >
            <div className="min-w-0 flex-1">
              <Link
                href={`/account/orders/${encodeURIComponent(order.order_number)}`}
                className="font-mono font-medium hover:underline"
              >
                {order.order_number}
              </Link>
              <p className="text-sm text-muted-foreground">
                {formatDate(order.created_at)} · {order.item_count}{" "}
                {order.item_count === 1 ? "item" : "items"}
              </p>
            </div>
            <StatusBadge status={order.status} />
            <p className="font-semibold tabular-nums">
              <span className="sr-only">Total: </span>
              {formatUsd(order.total_cents)}
            </p>
          </li>
        ))}
      </ul>
      <Pager page={page} pages={total_pages} />
    </>
  );
}
