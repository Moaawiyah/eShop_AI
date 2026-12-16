import "server-only";

import { serverApiForRequest } from "@/lib/api/server-client";

import {
  toDeadLetterApiQuery,
  toJobsApiQuery,
  toPriceHistoryApiQuery,
  type JobsQuery,
  type PriceHistoryQuery,
} from "./jobs-query";

/** Authenticated job and price history reads (the request's cookie is forwarded). */
export async function fetchJobs(query: JobsQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/jobs", {
    query: toJobsApiQuery(query),
  });
}

export async function fetchDeadLetter(page: number) {
  return (await serverApiForRequest()).get("/api/v1/admin/jobs/dead-letter", {
    query: toDeadLetterApiQuery(page),
  });
}

export async function fetchJob(jobId: number) {
  return (await serverApiForRequest()).get("/api/v1/admin/jobs/{job_id}", {
    path: { job_id: jobId },
  });
}

export async function fetchPriceHistory(query: PriceHistoryQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/price-history", {
    query: toPriceHistoryApiQuery(query),
  });
}
