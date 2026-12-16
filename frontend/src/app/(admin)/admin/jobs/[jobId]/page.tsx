import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { JobDetailView } from "@/components/admin/jobs/job-detail";
import { LoadError } from "@/components/admin/load-error";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import { fetchJob } from "@/lib/admin/jobs-server";
import { loadResult, pageParam } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";

export const metadata: Metadata = { title: "Job · Admin" };

type Params = Promise<{ jobId: string }>;

async function DetailContent({ params }: { params: Params }) {
  const { jobId: raw } = await params;
  const jobId = pageParam(raw);
  if (String(jobId) !== raw) notFound();
  const [job, access] = await Promise.all([
    loadResult(() => fetchJob(jobId)),
    loadAdminAccess(),
  ]);
  if (!job.ok && job.code === "job_not_found") notFound();
  return (
    <AdminPage permission="jobs.read">
      <PageHeader title={`Job #${jobId}`}>
        <Link href="/admin/jobs" className="text-primary underline">
          Back to jobs
        </Link>
      </PageHeader>
      {job.ok ? (
        <JobDetailView
          job={job.data}
          canWrite={hasPermission(access.permissions, "jobs.write")}
        />
      ) : (
        <LoadError message={job.message} correlationId={job.correlationId} />
      )}
    </AdminPage>
  );
}

export default function AdminJobPage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <DetailContent params={params} />
    </Suspense>
  );
}
