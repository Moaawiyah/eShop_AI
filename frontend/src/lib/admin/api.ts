import { browserApi } from "@/lib/api/browser-client";
import type {
  AdjustmentRequest,
  AdminCategory,
  AdminOrderDetail,
  AdminProduct,
  AdminUser,
  AttributesReplace,
  CategoryCreate,
  CategoryMove,
  CategoryUpdate,
  CategoryVersion,
  CustomerDetail,
  ProductCreate,
  ProductStatusChange,
  ProductUpdate,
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

const PRODUCTS = "/api/v1/admin/products";
const CATEGORIES = "/api/v1/admin/categories";

/** Browser-side catalog writes (CSRF token added by the client). */
export const catalogApi = {
  getProduct: (id: number) =>
    browserApi.get("/api/v1/admin/products/{product_id}", {
      path: { product_id: id },
    }),
  getCategories: () => browserApi.get("/api/v1/admin/categories"),
  createProduct: (body: ProductCreate) =>
    browserApi.request<AdminProduct>("POST", PRODUCTS, { body }),
  updateProduct: (id: number, body: ProductUpdate) =>
    browserApi.request<AdminProduct>("PATCH", `${PRODUCTS}/${id}`, { body }),
  setStatus: (id: number, body: ProductStatusChange) =>
    browserApi.request<AdminProduct>("POST", `${PRODUCTS}/${id}/status`, {
      body,
    }),
  createCategory: (body: CategoryCreate) =>
    browserApi.request<AdminCategory>("POST", CATEGORIES, { body }),
  updateCategory: (id: number, body: CategoryUpdate) =>
    browserApi.request<AdminCategory>("PATCH", `${CATEGORIES}/${id}`, {
      body,
    }),
  moveCategory: (id: number, body: CategoryMove) =>
    browserApi.request<AdminCategory>("POST", `${CATEGORIES}/${id}/move`, {
      body,
    }),
  archiveCategory: (id: number, body: CategoryVersion) =>
    browserApi.request<AdminCategory>("POST", `${CATEGORIES}/${id}/archive`, {
      body,
    }),
  restoreCategory: (id: number, body: CategoryVersion) =>
    browserApi.request<AdminCategory>("POST", `${CATEGORIES}/${id}/restore`, {
      body,
    }),
  setAttributes: (id: number, body: AttributesReplace) =>
    browserApi.request<AdminCategory>("PUT", `${CATEGORIES}/${id}/attributes`, {
      body,
    }),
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
