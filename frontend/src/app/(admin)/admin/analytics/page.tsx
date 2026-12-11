import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { AnalyticsView } from "@/components/admin/analytics/analytics-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { parseAnalyticsQuery } from "@/lib/admin/analytics-query";
import { loadResult } from "@/lib/admin/load";
import { fetchAnalytics } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Analytics · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function AnalyticsContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parseAnalyticsQuery(await searchParams);
  return (
    <AdminPage permission="dashboard.read">
      <PageHeader title="Analytics">
        Simulated sales trends, top products and category performance. Times are
        UTC.
      </PageHeader>
      <AnalyticsView
        query={query}
        result={await loadResult(() => fetchAnalytics(query))}
      />
    </AdminPage>
  );
}

export default function AdminAnalyticsPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <AnalyticsContent searchParams={searchParams} />
    </Suspense>
  );
}
