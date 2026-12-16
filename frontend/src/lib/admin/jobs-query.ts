import {
  dayStart,
  first,
  nextDayStart,
  oneOf,
  pageEntry,
  positiveInt,
  serializeParams,
  validDay,
  type RawParams,
} from "./query-params";

export const JOB_STATUSES = [
  "queued",
  "running",
  "succeeded",
  "partially_succeeded",
  "failed",
  "cancelled",
] as const;
export type JobStatusFilter = (typeof JOB_STATUSES)[number];

export const JOB_STATUS_LABELS: Readonly<Record<JobStatusFilter, string>> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  partially_succeeded: "Partially succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const JOBS_PAGE_SIZE = 20;
const JOB_TYPE = /^[a-z0-9_.-]{1,60}$/;

export type JobsQuery = {
  status?: JobStatusFilter;
  jobType?: string;
  /** `YYYY-MM-DD` (UTC), inclusive. */
  from?: string;
  /** `YYYY-MM-DD` (UTC), inclusive; sent to the API as the next day. */
  to?: string;
  page: number;
};

/** Job filters from the URL; invalid values are dropped. */
export function parseJobsQuery(params: RawParams): JobsQuery {
  const jobType = first(params.job_type, 60);
  return {
    status: oneOf(first(params.status), JOB_STATUSES),
    jobType: jobType && JOB_TYPE.test(jobType) ? jobType : undefined,
    from: validDay(first(params.from)),
    to: validDay(first(params.to)),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializeJobsQuery(query: JobsQuery): string {
  return serializeParams([
    ["status", query.status],
    ["job_type", query.jobType],
    ["from", query.from],
    ["to", query.to],
    pageEntry(query.page),
  ]);
}

export function toJobsApiQuery(query: JobsQuery) {
  return {
    status: query.status,
    job_type: query.jobType,
    from: query.from ? dayStart(query.from) : undefined,
    to: query.to ? nextDayStart(query.to) : undefined,
    page: query.page,
    page_size: JOBS_PAGE_SIZE,
  };
}

export function toDeadLetterApiQuery(page: number) {
  return { page, page_size: JOBS_PAGE_SIZE };
}

export type PriceHistoryQuery = {
  productId?: number;
  source?: string;
  simulated?: boolean;
  from?: string;
  to?: string;
  page: number;
};

export const PRICE_PAGE_SIZE = 25;
const SOURCE = /^[a-z0-9_.:-]{1,60}$/;

export function parsePriceHistoryQuery(params: RawParams): PriceHistoryQuery {
  const source = first(params.source, 60);
  const simulated = oneOf(first(params.simulated), ["true", "false"] as const);
  return {
    productId: positiveInt(first(params.product_id)),
    source: source && SOURCE.test(source) ? source : undefined,
    simulated: simulated === undefined ? undefined : simulated === "true",
    from: validDay(first(params.from)),
    to: validDay(first(params.to)),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializePriceHistoryQuery(query: PriceHistoryQuery): string {
  return serializeParams([
    ["product_id", query.productId],
    ["source", query.source],
    ["simulated", query.simulated?.toString()],
    ["from", query.from],
    ["to", query.to],
    pageEntry(query.page),
  ]);
}

export function toPriceHistoryApiQuery(query: PriceHistoryQuery) {
  return {
    product_id: query.productId,
    source: query.source,
    simulated: query.simulated,
    from: query.from ? dayStart(query.from) : undefined,
    to: query.to ? nextDayStart(query.to) : undefined,
    page: query.page,
    page_size: PRICE_PAGE_SIZE,
  };
}
