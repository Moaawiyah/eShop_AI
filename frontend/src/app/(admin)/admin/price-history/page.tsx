import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { PriceHistoryView } from "@/components/admin/price-history/price-history-view";
import { fetchPriceHistory } from "@/lib/admin/jobs-server";
import { parsePriceHistoryQuery } from "@/lib/admin/jobs-query";
import { loadResult } from "@/lib/admin/load";

export const metadata: Metadata = { title: "Price history · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function PriceHistoryContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parsePriceHistoryQuery(await searchParams);
  return (
    <AdminPage permission="imports.read">
      <PageHeader title="Price history">
        Every price change with its old and new price and source. Times are UTC.
      </PageHeader>
      <PriceHistoryView
        query={query}
        result={await loadResult(() => fetchPriceHistory(query))}
      />
    </AdminPage>
  );
}

export default function AdminPriceHistoryPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <PriceHistoryContent searchParams={searchParams} />
    </Suspense>
  );
}
