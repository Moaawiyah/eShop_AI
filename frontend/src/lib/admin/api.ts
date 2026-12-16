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
  DuplicateCandidate,
  DuplicateDecision,
  ImportDryRun,
  ImportJob,
  PriceApproval,
  PriceSyncRequest,
  Job,
  ProductCreate,
  ProductStatusChange,
  ProductUpdate,
  StockItem,
  RetryRecords,
} from "@/lib/api/models";

const USERS = "/api/v1/admin/users";

/** Browser-side role management; the client adds the CSRF token to writes. */
export const rolesApi = {
  findByEmail: (email: string) =>
    browserApi.get("/api/v1/admin/users/by-email", { query: { email } }),
  grantRole: (userId: number, role: string) =>
    browserApi.request<AdminUser>(
      "PUT",
      `${USERS}/${userId}/roles/${encodeURIComponent(role)}`,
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

const IMPORT_UPLOAD_TIMEOUT_MS = 120_000;

/** The file as a request body with the content type its extension implies. */
export function importBody(file: File): Blob {
  const json = file.name.toLowerCase().endsWith(".json");
  return new Blob([file], { type: json ? "application/json" : "text/csv" });
}

export const importsApi = {
  /** Validates the file on the server without writing the catalog. */
  dryRun: (file: File, source: string) =>
    browserApi.request<ImportDryRun>(
      "POST",
      `${ADMIN}/imports/dry-runs?${new URLSearchParams({ filename: file.name, source })}`,
      { body: importBody(file), timeoutMs: IMPORT_UPLOAD_TIMEOUT_MS },
    ),
  confirm: (uploadId: number) =>
    browserApi.request<ImportJob>("POST", `${ADMIN}/imports`, {
      body: { upload_id: uploadId },
    }),
  retry: (importId: number) =>
    browserApi.request<ImportJob>("POST", `${ADMIN}/imports/${importId}/retry`),
  /** Records a person's decision on a probable duplicate; nothing is merged. */
  decide: (
    importId: number,
    candidateId: number,
    decision: DuplicateDecision,
  ) =>
    browserApi.request<DuplicateCandidate>(
      "POST",
      `${ADMIN}/imports/${importId}/duplicates/${candidateId}/decision`,
      { body: { decision } },
    ),
  /** Retries only the failed and released records as a new linked import. */
  retryRecords: (importId: number) =>
    browserApi.request<RetryRecords>(
      "POST",
      `${ADMIN}/imports/${importId}/retry-records`,
    ),
};

const PRICE_SYNC = `${ADMIN}/price-sync`;

export const priceSyncApi = {
  /** Requests in one window share a run; the server answers 202 either way. */
  runNow: () =>
    browserApi.request<PriceSyncRequest>("POST", `${PRICE_SYNC}/runs`),
  approve: (approvalId: number) =>
    browserApi.request<PriceApproval>(
      "POST",
      `${PRICE_SYNC}/approvals/${approvalId}/approve`,
    ),
  reject: (approvalId: number) =>
    browserApi.request<PriceApproval>(
      "POST",
      `${PRICE_SYNC}/approvals/${approvalId}/reject`,
    ),
};

export const jobsApi = {
  /** A new job linked to this one; the original stays in the history. */
  retry: (jobId: number) =>
    browserApi.request<Job>("POST", `${ADMIN}/jobs/${jobId}/retry`),
  /** Removes a dead-lettered job from the queue view; the record is kept. */
  discard: (jobId: number) =>
    browserApi.request<Job>("POST", `${ADMIN}/jobs/${jobId}/discard`),
};
