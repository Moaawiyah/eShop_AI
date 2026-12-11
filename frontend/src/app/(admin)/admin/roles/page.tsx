import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { PageHeader } from "@/components/admin/page-header";
import { RolesView } from "@/components/admin/roles/roles-view";
import { Skeleton } from "@/components/ui/skeleton";
import { loadResult, pageParam } from "@/lib/admin/load";
import { fetchStaff } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Roles · Admin" };

type SearchParams = Promise<{ page?: string | string[] }>;

async function RolesContent({ searchParams }: { searchParams: SearchParams }) {
  const page = pageParam((await searchParams).page);
  return (
    <AdminPage permission="roles.manage">
      <PageHeader title="Roles">
        Grant or revoke back-office access. Changes sign the user out
        everywhere.
      </PageHeader>
      <RolesView staff={await loadResult(() => fetchStaff(page))} />
    </AdminPage>
  );
}

export default function AdminRolesPage({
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
      <RolesContent searchParams={searchParams} />
    </Suspense>
  );
}
