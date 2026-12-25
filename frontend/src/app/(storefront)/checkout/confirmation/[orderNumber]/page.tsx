import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { forCustomer } from "@/components/account/staff-account-notice";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { OrderConfirmation } from "@/components/orders/order-confirmation";
import { requireCustomer } from "@/lib/auth/require-customer";
import { loadOrder } from "@/lib/commerce/load-order";

export const metadata: Metadata = { title: "Order confirmation" };

type Params = Promise<{ orderNumber: string }>;

async function ConfirmationContent({ params }: { params: Params }) {
  const { orderNumber } = await params;
  await requireCustomer(`/account/orders/${encodeURIComponent(orderNumber)}`);
  return forCustomer(
    () => loadOrder(orderNumber),
    (order) => {
      // Only an order that passed payment is a confirmation.
      if (order.status === "payment_failed") notFound();
      return <OrderConfirmation order={order} />;
    },
    { standalone: true },
  );
}

export default function ConfirmationPage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <ConfirmationContent params={params} />
    </Suspense>
  );
}
