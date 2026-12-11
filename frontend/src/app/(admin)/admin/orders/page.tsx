import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { OrdersView } from "@/components/admin/orders/orders-view";
import { PageHeader } from "@/components/admin/page-header";
import { loadResult } from "@/lib/admin/load";
import { parseOrdersQuery } from "@/lib/admin/orders-query";
import { fetchOrders } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Orders · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function OrdersContent({ searchParams }: { searchParams: SearchParams }) {
  const query = parseOrdersQuery(await searchParams);
  return (
    <AdminPage permission="orders.read">
      <PageHeader title="Orders">
        Search, filter and fulfil customer orders. Times are UTC.
      </PageHeader>
      <OrdersView
        query={query}
        result={await loadResult(() => fetchOrders(query))}
      />
    </AdminPage>
  );
}

export default function AdminOrdersPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <OrdersContent searchParams={searchParams} />
    </Suspense>
  );
}
