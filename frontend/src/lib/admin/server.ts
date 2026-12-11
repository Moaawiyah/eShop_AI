import "server-only";

import { cache } from "react";

import type { DashboardPeriod } from "@/lib/api/models";
import { serverApiForRequest } from "@/lib/api/server-client";

import { toApiQuery, type AuditQuery } from "./audit-query";

export const STAFF_PAGE_SIZE = 20;

/**
 * Authenticated admin reads (the request's cookie is forwarded). Call them
 * inside a Suspense boundary. Later page tasks add their reads here.
 */
export const fetchStaff = cache(async (page: number) =>
  (await serverApiForRequest()).get("/api/v1/admin/users", {
    query: { page, page_size: STAFF_PAGE_SIZE },
  }),
);

export async function fetchDashboard(period: DashboardPeriod) {
  return (await serverApiForRequest()).get("/api/v1/admin/dashboard", {
    query: { period },
  });
}

export async function fetchAudit(query: AuditQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/audit", {
    query: toApiQuery(query),
  });
}
