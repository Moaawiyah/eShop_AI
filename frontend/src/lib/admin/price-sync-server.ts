import "server-only";

import { serverApiForRequest } from "@/lib/api/server-client";

import {
  RUNS_SHOWN,
  toApprovalsApiQuery,
  type PriceSyncQuery,
} from "./price-sync-query";

/** Authenticated price sync reads (the request's cookie is forwarded). */
export async function fetchPriceSyncRuns() {
  return (await serverApiForRequest()).get("/api/v1/admin/price-sync/runs", {
    query: { limit: RUNS_SHOWN },
  });
}

export async function fetchPriceApprovals(query: PriceSyncQuery) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/price-sync/approvals",
    { query: toApprovalsApiQuery(query) },
  );
}
