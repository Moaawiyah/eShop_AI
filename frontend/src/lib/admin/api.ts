import { browserApi } from "@/lib/api/browser-client";
import type {
  AdjustmentRequest,
  AdminOrderDetail,
  AdminUser,
  CustomerDetail,
  StockItem,
} from "@/lib/api/models";

import { ADMIN_ROLE } from "./permissions";

const USERS = "/api/v1/admin/users";

/** Browser-side role management; the client adds the CSRF token to writes. */
export const rolesApi = {
  findByEmail: (email: string) =>
    browserApi.get("/api/v1/admin/users/by-email", { query: { email } }),
  grantAdministrator: (userId: number) =>
    browserApi.request<AdminUser>(
      "PUT",
      `${USERS}/${userId}/roles/${ADMIN_ROLE}`,
    ),
  revokeRole: (userId: number, role: string) =>
    browserApi.request<AdminUser>(
      "DELETE",
      `${USERS}/${userId}/roles/${encodeURIComponent(role)}`,
    ),
};

const ADMIN = "/api/v1/admin";

export const inventoryApi = {
  adjust: (productId: number, body: AdjustmentRequest) =>
    browserApi.request("POST", `${ADMIN}/inventory/${productId}/adjustments`, {
      body,
    }),
  setThreshold: (productId: number, lowStockThreshold: number) =>
    browserApi.request<StockItem>(
      "PUT",
      `${ADMIN}/inventory/${productId}/low-stock-threshold`,
      { body: { low_stock_threshold: lowStockThreshold } },
    ),
};

export const ordersApi = {
  transition: (orderNumber: string, status: string, note?: string) =>
    browserApi.request<AdminOrderDetail>(
      "POST",
      `${ADMIN}/orders/${encodeURIComponent(orderNumber)}/transitions`,
      { body: { status, note: note || null } },
    ),
};

export const customersApi = {
  setActive: (userId: number, active: boolean) =>
    browserApi.request<CustomerDetail>(
      "POST",
      `${ADMIN}/customers/${userId}/${active ? "enable" : "disable"}`,
    ),
};
