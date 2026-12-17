/** The back-office roles (SECURITY.md 7). The backend enforces; this only describes. */
export type RoleInfo = { value: string; label: string; description: string };

export const ROLES: readonly RoleInfo[] = [
  {
    value: "administrator",
    label: "Administrator",
    description:
      "Everything: catalog, inventory, orders, customers (including disabling accounts), the full audit log, the dashboard and role management.",
  },
  {
    value: "catalog_manager",
    label: "Catalog Manager",
    description:
      "Manages products, categories and inventory. Sees only their own audit entries. No orders, customers or roles.",
  },
  {
    value: "order_manager",
    label: "Order Manager",
    description:
      "Manages orders and the order dashboard; reads masked customers, products and inventory. Cannot disable accounts. Sees only their own audit entries.",
  },
  {
    value: "devops_operator",
    label: "DevOps Operator",
    description:
      "Read-only view of background jobs and import history, plus operational dashboards and the DevOps assistant (future milestones). Cannot retry, discard or change anything. No customer, order, catalog, audit or role access.",
  },
];

export function roleLabel(value: string): string {
  return ROLES.find((role) => role.value === value)?.label ?? value;
}
