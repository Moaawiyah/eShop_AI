import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { CustomerDetailView } from "@/components/admin/customers/customer-detail";
import { LoadError } from "@/components/admin/load-error";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import { loadResult, pageParam } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import { fetchCustomer } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Customer · Admin" };

type Params = Promise<{ customerId: string }>;

async function CustomerContent({ params }: { params: Params }) {
  const raw = (await params).customerId;
  const id = pageParam(raw);
  if (String(id) !== raw) notFound();
  const access = await loadAdminAccess();
  const result = await loadResult(() => fetchCustomer(id));
  return (
    <AdminPage permission="customers.read">
      {result.ok ? (
        <CustomerDetailView
          customer={result.data}
          canWrite={hasPermission(access.permissions, "customers.write")}
        />
      ) : (
        <>
          <PageHeader title="Customer">
            <Link href="/admin/customers" className="text-primary underline">
              Back to customers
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

export default function AdminCustomerPage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <CustomerContent params={params} />
    </Suspense>
  );
}
