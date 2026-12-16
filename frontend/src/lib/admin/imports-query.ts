import {
  first,
  oneOf,
  pageEntry,
  positiveInt,
  serializeParams,
  type RawParams,
} from "./query-params";

export const IMPORT_STATUSES = [
  "queued",
  "running",
  "succeeded",
  "partially_succeeded",
  "failed",
  "cancelled",
] as const;
export type ImportStatusFilter = (typeof IMPORT_STATUSES)[number];

export const IMPORT_STATUS_LABELS: Readonly<
  Record<ImportStatusFilter, string>
> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  partially_succeeded: "Partially succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const IMPORTS_PAGE_SIZE = 20;
export const ERRORS_PAGE_SIZE = 50;
export const DUPLICATES_PAGE_SIZE = 10;

export type ImportsQuery = { status?: ImportStatusFilter; page: number };

/** Job history filters from the URL; invalid values are dropped. */
export function parseImportsQuery(params: RawParams): ImportsQuery {
  return {
    status: oneOf(first(params.status), IMPORT_STATUSES),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializeImportsQuery(query: ImportsQuery): string {
  return serializeParams([["status", query.status], pageEntry(query.page)]);
}

export function toImportsApiQuery(query: ImportsQuery) {
  return {
    status: query.status,
    page: query.page,
    page_size: IMPORTS_PAGE_SIZE,
  };
}
