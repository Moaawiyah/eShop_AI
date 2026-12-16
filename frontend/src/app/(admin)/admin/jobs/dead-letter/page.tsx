import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { DeadLetterView } from "@/components/admin/jobs/jobs-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { fetchDeadLetter } from "@/lib/admin/jobs-server";
import { loadResult, pageParam } from "@/lib/admin/load";

export const metadata: Metadata = { title: "Dead-letter queue · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function DeadLetterContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const page = pageParam((await searchParams).page);
  return (
    <AdminPage permission="jobs.read">
      <PageHeader title="Dead-letter queue">
        Jobs that failed after their last attempt. Open one to retry or discard
        it.{" "}
        <Link href="/admin/jobs" className="text-primary underline">
          Back to jobs
        </Link>
      </PageHeader>
      <DeadLetterView result={await loadResult(() => fetchDeadLetter(page))} />
    </AdminPage>
  );
}

export default function AdminDeadLetterPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <DeadLetterContent searchParams={searchParams} />
    </Suspense>
  );
}
