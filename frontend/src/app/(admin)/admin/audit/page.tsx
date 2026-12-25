import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { AuditView } from "@/components/admin/audit/audit-view";
import { PageHeader } from "@/components/admin/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { loadAdminAccess } from "@/lib/admin/access";
import { parseAuditQuery } from "@/lib/admin/audit-query";
import { loadResult } from "@/lib/admin/load";
import { auditOwnOnly } from "@/lib/admin/permissions";
import { fetchAudit } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Audit · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function AuditContent({ searchParams }: { searchParams: SearchParams }) {
  const parsed = parseAuditQuery(await searchParams);
  const ownOnly = auditOwnOnly((await loadAdminAccess()).permissions);
  const query = ownOnly ? { ...parsed, actorId: undefined } : parsed;
  return (
    <AdminPage permission={["audit.read", "audit.read_own"]}>
      <PageHeader title="Audit">
        Changes and security events, newest first. Times are UTC.
      </PageHeader>
      <AuditView
        ownOnly={ownOnly}
        query={query}
        result={await loadResult(() => fetchAudit(query))}
      />
    </AdminPage>
  );
}

export default function AdminAuditPage({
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
      <AuditContent searchParams={searchParams} />
    </Suspense>
  );
}
