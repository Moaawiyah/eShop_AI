import type { Sample } from "./admin-fixtures";

export type AdminPageDef = { name: string; path: (sample: Sample) => string };

/** Every back-office page the accessibility and responsive specs visit. */
export const ADMIN_PAGES: AdminPageDef[] = [
  { name: "dashboard", path: () => "/admin" },
  { name: "analytics", path: () => "/admin/analytics?period=90d&compare=1" },
  { name: "products list", path: () => "/admin/products" },
  { name: "product edit", path: (s) => `/admin/products/${s.productId}` },
  { name: "product new", path: () => "/admin/products/new" },
  { name: "categories", path: () => "/admin/categories" },
  { name: "inventory", path: () => "/admin/inventory?status=all" },
  { name: "product stock history", path: (s) => `/admin/inventory/${s.productId}` },
  { name: "stock movements", path: () => "/admin/inventory/movements" },
  { name: "imports", path: () => "/admin/imports" },
  { name: "price sync", path: () => "/admin/price-sync" },
  { name: "price history", path: () => "/admin/price-history" },
  { name: "jobs", path: () => "/admin/jobs?status=failed" },
  { name: "dead-letter queue", path: () => "/admin/jobs/dead-letter" },
  { name: "orders list", path: () => "/admin/orders" },
  { name: "order detail", path: (s) => `/admin/orders/${s.orderNumber}` },
  { name: "customers list", path: () => "/admin/customers" },
  { name: "customer detail", path: (s) => `/admin/customers/${s.customerId}` },
  { name: "audit", path: () => "/admin/audit" },
  { name: "roles", path: () => "/admin/roles" },
];
