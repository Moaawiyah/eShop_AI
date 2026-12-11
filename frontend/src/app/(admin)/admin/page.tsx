import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { PageHeader } from "@/components/admin/page-header";

export const metadata: Metadata = { title: "Dashboard · Admin" };

/** Headings only: the KPIs arrive with the dashboard task. */
export default function AdminDashboardPage() {
  return (
    <Suspense fallback={null}>
      <AdminPage permission="dashboard.read">
        <PageHeader title="Dashboard" />
        <section aria-labelledby="dashboard-overview">
          <h2 id="dashboard-overview" className="text-lg font-semibold">
            Overview
          </h2>
        </section>
      </AdminPage>
    </Suspense>
  );
}
