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

export const STOCK_FILTERS = [
  "attention",
  "in_stock",
  "low_stock",
  "out_of_stock",
  "all",
] as const;
export type StockView = (typeof STOCK_FILTERS)[number];

export const MOVEMENT_REASONS = [
  "sale",
  "cancellation",
  "adjustment",
  "received",
  "returned",
  "damaged",
  "lost",
  "correction",
] as const;
export type MovementReasonFilter = (typeof MOVEMENT_REASONS)[number];

export const INVENTORY_PAGE_SIZE = 20;
export const MOVEMENTS_PAGE_SIZE = 25;

export type InventoryQuery = { q?: string; status: StockView; page: number };

/** Stock list filters; no `status` parameter means the "attention" view. */
export function parseInventoryQuery(params: RawParams): InventoryQuery {
  return {
    q: first(params.q),
    status: oneOf(first(params.status), STOCK_FILTERS) ?? "attention",
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializeInventoryQuery(query: InventoryQuery): string {
  return serializeParams([
    ["q", query.q],
    ["status", query.status === "attention" ? undefined : query.status],
    pageEntry(query.page),
  ]);
}

export function toInventoryApiQuery(query: InventoryQuery) {
  return {
    q: query.q,
    status: query.status === "all" ? undefined : query.status,
    page: query.page,
    page_size: INVENTORY_PAGE_SIZE,
  };
}

export type MovementsQuery = {
  productId?: number;
  reason?: MovementReasonFilter;
  /** `YYYY-MM-DD`, inclusive. */
  from?: string;
  /** `YYYY-MM-DD`, inclusive (sent as the next day, exclusive). */
  to?: string;
  page: number;
};

export function parseMovementsQuery(params: RawParams): MovementsQuery {
  return {
    productId: positiveInt(first(params.product_id)),
    reason: oneOf(first(params.reason), MOVEMENT_REASONS),
    from: validDay(first(params.from)),
    to: validDay(first(params.to)),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializeMovementsQuery(query: MovementsQuery): string {
  return serializeParams([
    ["product_id", query.productId],
    ["reason", query.reason],
    ["from", query.from],
    ["to", query.to],
    pageEntry(query.page),
  ]);
}

export function toMovementsApiQuery(query: MovementsQuery) {
  return {
    product_id: query.productId,
    reason: query.reason,
    from: query.from ? dayStart(query.from) : undefined,
    to: query.to ? nextDayStart(query.to) : undefined,
    page: query.page,
    page_size: MOVEMENTS_PAGE_SIZE,
  };
}
