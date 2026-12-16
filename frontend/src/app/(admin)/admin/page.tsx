import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { DashboardView } from "@/components/admin/dashboard/dashboard-view";
import { PageHeader } from "@/components/admin/page-header";
import { NoSections } from "@/components/admin/no-sections";
import { Skeleton } from "@/components/ui/skeleton";
import { loadAdminAccess } from "@/lib/admin/access";
import { firstVisibleHref } from "@/lib/admin/nav";
import { hasPermission } from "@/lib/admin/permissions";
import { redirect } from "next/navigation";
import { parsePeriod } from "@/lib/admin/dashboard";
import { loadResult } from "@/lib/admin/load";
import { fetchDashboard } from "@/lib/admin/server";
import { fetchImports } from "@/lib/admin/imports-server";
import { RECENT_IMPORTS_COUNT } from "@/components/admin/dashboard/recent-imports-card";

export const metadata: Metadata = { title: "Dashboard · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function DashboardContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const period = parsePeriod((await searchParams).period);
  const { permissions } = await loadAdminAccess();
  if (!hasPermission(permissions, "dashboard.read")) {
    // Partial roles land on their first section instead of a 403.
    const href = firstVisibleHref(permissions);
    if (href === null) return <NoSections />;
    redirect(href);
  }
  const imports = hasPermission(permissions, "imports.read")
    ? await loadResult(() => fetchImports({ page: 1 }, RECENT_IMPORTS_COUNT))
    : null;
  return (
    <AdminPage permission="dashboard.read">
      <PageHeader title="Dashboard">
        Simulated sales and stock at a glance. Times are UTC.
      </PageHeader>
      <DashboardView
        period={period}
        result={await loadResult(() => fetchDashboard(period))}
        imports={imports}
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
