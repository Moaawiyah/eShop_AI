import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { ImportDetailView } from "@/components/admin/imports/import-detail";
import { LoadError } from "@/components/admin/load-error";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import {
  fetchDuplicates,
  fetchImport,
  fetchImportErrors,
} from "@/lib/admin/imports-server";
import { loadResult, pageParam } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";

export const metadata: Metadata = { title: "Import · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;
type Params = Promise<{ importId: string }>;

async function DetailContent({
  params,
  searchParams,
}: {
  params: Params;
  searchParams: SearchParams;
}) {
  const { importId: raw } = await params;
  const importId = pageParam(raw);
  if (String(importId) !== raw) notFound();
  const page = pageParam((await searchParams).page);
  const duplicatePage = pageParam((await searchParams).dpage);
  const [job, errors, duplicates, access] = await Promise.all([
    loadResult(() => fetchImport(importId)),
    loadResult(() => fetchImportErrors(importId, page)),
    loadResult(() => fetchDuplicates(importId, duplicatePage)),
    loadAdminAccess(),
  ]);
  if (!job.ok && job.code === "import_not_found") notFound();
  return (
    <AdminPage permission="imports.read">
      <PageHeader title={`Import #${importId}`}>
        <Link href="/admin/imports" className="text-primary underline">
          Back to imports
        </Link>
      </PageHeader>
      {job.ok ? (
        <ImportDetailView
          job={job.data}
          errors={errors}
          duplicates={duplicates}
          canWrite={hasPermission(access.permissions, "imports.write")}
        />
      ) : (
        <LoadError message={job.message} correlationId={job.correlationId} />
      )}
    </AdminPage>
  );
}

export default function AdminImportPage({
  params,
  searchParams,
}: {
  params: Params;
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <DetailContent params={params} searchParams={searchParams} />
    </Suspense>
  );
}
