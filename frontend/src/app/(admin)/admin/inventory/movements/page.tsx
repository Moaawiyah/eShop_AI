import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { MovementsView } from "@/components/admin/inventory/movements-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { parseMovementsQuery } from "@/lib/admin/inventory-query";
import { loadResult } from "@/lib/admin/load";
import { fetchMovements } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Stock movements · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function MovementsContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parseMovementsQuery(await searchParams);
  return (
    <AdminPage permission="inventory.read">
      <PageHeader title="Stock movements">
        Every sale, cancellation and adjustment, newest first. Times are UTC.{" "}
        <Link href="/admin/inventory" className="text-primary underline">
          Back to inventory
        </Link>
      </PageHeader>
      <MovementsView
        query={query}
        basePath="/admin/inventory/movements"
        perProduct={false}
        result={await loadResult(() => fetchMovements(query))}
      />
    </AdminPage>
  );
}

export default function AdminMovementsPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <MovementsContent searchParams={searchParams} />
    </Suspense>
  );
}
