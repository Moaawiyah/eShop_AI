import {
  first,
  oneOf,
  pageEntry,
  positiveInt,
  serializeParams,
  type RawParams,
} from "./query-params";

export const APPROVAL_STATUSES = [
  "pending",
  "approved",
  "rejected",
  "superseded",
] as const;
export type ApprovalStatusFilter = (typeof APPROVAL_STATUSES)[number];

export const APPROVAL_STATUS_LABELS: Readonly<
  Record<ApprovalStatusFilter, string>
> = {
  pending: "Held",
  approved: "Approved",
  rejected: "Rejected",
  superseded: "Superseded",
};

export const APPROVALS_PAGE_SIZE = 20;
export const RUNS_SHOWN = 5;

/** `status` undefined means every decision state ("All"). */
export type PriceSyncQuery = { status?: ApprovalStatusFilter; page: number };

/** Held changes are the default view; invalid values are dropped. */
export function parsePriceSyncQuery(params: RawParams): PriceSyncQuery {
  const raw = first(params.status);
  return {
    status:
      raw === "all" ? undefined : (oneOf(raw, APPROVAL_STATUSES) ?? "pending"),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializePriceSyncQuery(query: PriceSyncQuery): string {
  return serializeParams([
    ["status", query.status ?? "all"],
    pageEntry(query.page),
  ]);
}

export function toApprovalsApiQuery(query: PriceSyncQuery) {
  return {
    status: query.status,
    page: query.page,
    page_size: APPROVALS_PAGE_SIZE,
  };
}
