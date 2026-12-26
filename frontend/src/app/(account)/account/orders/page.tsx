import type { Metadata } from "next";
import { Suspense } from "react";

import { forCustomer } from "@/components/account/staff-account-notice";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { OrderListView } from "@/components/orders/order-list";
import { requireCustomer } from "@/lib/auth/require-customer";
import { fetchOrders } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Your orders" };

type SearchParams = Promise<{ page?: string | string[] }>;

function pageNumber(raw: string | string[] | undefined): number {
  const value = Number(typeof raw === "string" ? raw : raw?.[0]);
  return Number.isSafeInteger(value) && value >= 1 ? value : 1;
}

async function OrdersContent({ searchParams }: { searchParams: SearchParams }) {
  const page = pageNumber((await searchParams).page);
  await requireCustomer("/account/orders");
  return forCustomer(
    () => fetchOrders(page),
    (orders) => <OrderListView orders={orders} />,
  );
}

export default function OrdersPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <h1 className="mb-6 text-title font-semibold">Your orders</h1>
      <Suspense fallback={<PageSkeleton />}>
        <OrdersContent searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
