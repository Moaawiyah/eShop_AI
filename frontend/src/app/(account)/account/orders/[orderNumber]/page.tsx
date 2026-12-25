import type { Metadata } from "next";
import { Suspense } from "react";

import { forCustomer } from "@/components/account/staff-account-notice";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { OrderDetailView } from "@/components/orders/order-detail-view";
import { requireCustomer } from "@/lib/auth/require-customer";
import { loadOrder } from "@/lib/commerce/load-order";

export const metadata: Metadata = { title: "Order details" };

type Params = Promise<{ orderNumber: string }>;

async function OrderContent({ params }: { params: Params }) {
  const { orderNumber } = await params;
  await requireCustomer(`/account/orders/${encodeURIComponent(orderNumber)}`);
  return forCustomer(
    () => loadOrder(orderNumber),
    (order) => <OrderDetailView order={order} />,
    { standalone: true },
  );
}

/** Dynamic: an order is private to its customer; unknown numbers are 404. */
export default function OrderPage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <OrderContent params={params} />
    </Suspense>
  );
}
