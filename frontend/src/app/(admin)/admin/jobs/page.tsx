import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { JobsView } from "@/components/admin/jobs/jobs-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { fetchJobs } from "@/lib/admin/jobs-server";
import { parseJobsQuery } from "@/lib/admin/jobs-query";
import { loadResult } from "@/lib/admin/load";

export const metadata: Metadata = { title: "Jobs · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function JobsContent({ searchParams }: { searchParams: SearchParams }) {
  const query = parseJobsQuery(await searchParams);
  return (
    <AdminPage permission="jobs.read">
      <PageHeader title="Jobs">
        Background jobs and their attempts. Times are UTC.{" "}
        <Link href="/admin/jobs/dead-letter" className="text-primary underline">
          Open the dead-letter queue
        </Link>
      </PageHeader>
      <JobsView
        query={query}
        result={await loadResult(() => fetchJobs(query))}
      />
    </AdminPage>
  );
}

export default function AdminJobsPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <JobsContent searchParams={searchParams} />
    </Suspense>
  );
}
