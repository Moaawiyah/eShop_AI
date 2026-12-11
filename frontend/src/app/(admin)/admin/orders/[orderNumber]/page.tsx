import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { LoadError } from "@/components/admin/load-error";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { AdminOrderDetailView } from "@/components/admin/orders/admin-order-detail";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import { fetchOrder } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Order · Admin" };

type Params = Promise<{ orderNumber: string }>;

async function OrderContent({ params }: { params: Params }) {
  const { orderNumber } = await params;
  const access = await loadAdminAccess();
  const result = await loadResult(() => fetchOrder(orderNumber));
  return (
    <AdminPage permission="orders.read">
      {result.ok ? (
        <AdminOrderDetailView
          order={result.data}
          canWrite={hasPermission(access.permissions, "orders.write")}
        />
      ) : (
        <>
          <PageHeader title="Order">
            <Link href="/admin/orders" className="text-primary underline">
              Back to orders
            </Link>
          </PageHeader>
          <LoadError
            message={result.message}
            correlationId={result.correlationId}
          />
        </>
      )}
    </AdminPage>
  );
}

export default function AdminOrderPage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <OrderContent params={params} />
    </Suspense>
  );
}
