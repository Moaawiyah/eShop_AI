import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { DashboardView } from "@/components/admin/dashboard/dashboard-view";
import { PageHeader } from "@/components/admin/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { parsePeriod } from "@/lib/admin/dashboard";
import { loadResult } from "@/lib/admin/load";
import { fetchDashboard } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Dashboard · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function DashboardContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const period = parsePeriod((await searchParams).period);
  return (
    <AdminPage permission="dashboard.read">
      <PageHeader title="Dashboard">
        Simulated sales and stock at a glance. Times are UTC.
      </PageHeader>
      <DashboardView
        period={period}
        result={await loadResult(() => fetchDashboard(period))}
      />
    </AdminPage>
  );
}

export default function AdminDashboardPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense
      fallback={
        <div role="status">
          <span className="sr-only">Loading</span>
          <Skeleton className="h-64 w-full" />
        </div>
      }
    >
      <DashboardContent searchParams={searchParams} />
    </Suspense>
  );
}
