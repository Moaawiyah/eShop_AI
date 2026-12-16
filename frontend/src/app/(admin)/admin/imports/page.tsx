import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { ImportUpload } from "@/components/admin/imports/import-upload";
import { ImportsView } from "@/components/admin/imports/imports-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import { parseImportsQuery } from "@/lib/admin/imports-query";
import { fetchImports } from "@/lib/admin/imports-server";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";

export const metadata: Metadata = { title: "Imports · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function ImportsContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parseImportsQuery(await searchParams);
  const access = await loadAdminAccess();
  const canWrite = hasPermission(access.permissions, "imports.write");
  return (
    <AdminPage permission="imports.read">
      <PageHeader title="Imports">
        Upload a CSV or JSON product file, check it, then confirm. Imports run
        in the background. Times are UTC.
      </PageHeader>
      <div className="space-y-10">
        {canWrite ? <ImportUpload /> : null}
        <ImportsView
          query={query}
          result={await loadResult(() => fetchImports(query))}
        />
      </div>
    </AdminPage>
  );
}

export default function AdminImportsPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <ImportsContent searchParams={searchParams} />
    </Suspense>
  );
}
