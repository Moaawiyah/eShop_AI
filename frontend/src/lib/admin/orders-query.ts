import type { OrderStatus } from "@/lib/api/models";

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

export const ORDER_STATUSES: readonly OrderStatus[] = [
  "pending_payment",
  "paid",
  "payment_failed",
  "processing",
  "shipped",
  "delivered",
  "cancelled",
  "refunded",
];

export const ORDERS_PAGE_SIZE = 20;

export type OrdersQuery = {
  /** Order-number prefix (3+ characters) or an exact email. */
  q?: string;
  status?: OrderStatus;
  from?: string;
  to?: string;
  page: number;
};

export function parseOrdersQuery(params: RawParams): OrdersQuery {
  return {
    q: first(params.q),
    status: oneOf(first(params.status), ORDER_STATUSES),
    from: validDay(first(params.from)),
    to: validDay(first(params.to)),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializeOrdersQuery(query: OrdersQuery): string {
  return serializeParams([
    ["q", query.q],
    ["status", query.status],
    ["from", query.from],
    ["to", query.to],
    pageEntry(query.page),
  ]);
}

export function toOrdersApiQuery(query: OrdersQuery) {
  return {
    q: query.q,
    status: query.status,
    from: query.from ? dayStart(query.from) : undefined,
    to: query.to ? nextDayStart(query.to) : undefined,
    page: query.page,
    page_size: ORDERS_PAGE_SIZE,
  };
}

export type CustomersQuery = { email?: string; page: number };
export const CUSTOMERS_PAGE_SIZE = 20;

export function parseCustomersQuery(params: RawParams): CustomersQuery {
  return {
    email: first(params.email, 254),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

export function serializeCustomersQuery(query: CustomersQuery): string {
  return serializeParams([["email", query.email], pageEntry(query.page)]);
}
