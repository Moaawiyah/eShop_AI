import "server-only";

import { cache } from "react";

import { serverApiForRequest } from "@/lib/api/server-client";

import {
  toInventoryApiQuery,
  toMovementsApiQuery,
  type InventoryQuery,
  type MovementsQuery,
} from "./inventory-query";
import {
  CUSTOMERS_PAGE_SIZE,
  toOrdersApiQuery,
  type CustomersQuery,
  type OrdersQuery,
} from "./orders-query";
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

export async function fetchAudit(query: AuditQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/audit", {
    query: toApiQuery(query),
  });
}

export async function fetchInventory(query: InventoryQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/inventory", {
    query: toInventoryApiQuery(query),
  });
}

export async function fetchMovements(query: MovementsQuery) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/inventory/movements",
    { query: toMovementsApiQuery(query) },
  );
}

export async function fetchProductMovements(
  productId: number,
  query: MovementsQuery,
) {
  const { product_id: _unused, ...rest } = toMovementsApiQuery(query);
  void _unused;
  return (await serverApiForRequest()).get(
    "/api/v1/admin/inventory/{product_id}/movements",
    { path: { product_id: productId }, query: rest },
  );
}

export async function fetchOrders(query: OrdersQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/orders", {
    query: toOrdersApiQuery(query),
  });
}

export async function fetchOrder(orderNumber: string) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/orders/{order_number}",
    { path: { order_number: orderNumber } },
  );
}

export async function fetchCustomers(query: CustomersQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/customers", {
    query: {
      email: query.email,
      page: query.page,
      page_size: CUSTOMERS_PAGE_SIZE,
    },
  });
}

export async function fetchCustomer(userId: number) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/customers/{user_id}",
    { path: { user_id: userId } },
  );
}
