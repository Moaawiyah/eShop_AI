import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { HeldChanges } from "@/components/admin/price-sync/held-changes";
import { RunNowAction } from "@/components/admin/price-sync/run-actions";
import { RunsSummary } from "@/components/admin/price-sync/runs-summary";
import { loadAdminAccess } from "@/lib/admin/access";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import { parsePriceSyncQuery } from "@/lib/admin/price-sync-query";
import {
  fetchPriceApprovals,
  fetchPriceSyncRuns,
} from "@/lib/admin/price-sync-server";

export const metadata: Metadata = { title: "Price sync · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function PriceSyncContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parsePriceSyncQuery(await searchParams);
  const access = await loadAdminAccess();
  const canWrite = hasPermission(access.permissions, "imports.write");
  const [runs, approvals] = await Promise.all([
    loadResult(() => fetchPriceSyncRuns()),
    loadResult(() => fetchPriceApprovals(query)),
  ]);
  return (
    <AdminPage permission="imports.read">
      <PageHeader title="Price sync">
        Simulated prices are synchronized on a schedule or on demand. Small
        changes apply at once; large ones wait here for approval. Times are UTC.
      </PageHeader>
      <div className="space-y-10">
        {canWrite ? <RunNowAction /> : null}
        <RunsSummary result={runs} />
        <HeldChanges query={query} result={approvals} canWrite={canWrite} />
      </div>
    </AdminPage>
  );
}

export default function AdminPriceSyncPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <PriceSyncContent searchParams={searchParams} />
    </Suspense>
  );
}
