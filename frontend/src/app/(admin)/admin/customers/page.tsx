import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { CustomersView } from "@/components/admin/customers/customers-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { loadResult } from "@/lib/admin/load";
import { parseCustomersQuery } from "@/lib/admin/orders-query";
import { fetchCustomers } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Customers · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function CustomersContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parseCustomersQuery(await searchParams);
  return (
    <AdminPage permission="customers.read">
      <PageHeader title="Customers">
        Names and emails are masked in the list. Search needs the exact email.
      </PageHeader>
      <CustomersView
        query={query}
        result={await loadResult(() => fetchCustomers(query))}
      />
    </AdminPage>
  );
}

export default function AdminCustomersPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <CustomersContent searchParams={searchParams} />
    </Suspense>
  );
}
