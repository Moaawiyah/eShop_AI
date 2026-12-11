import {
  ChartColumnIcon,
  LayoutDashboardIcon,
  type LucideIcon,
  PackageIcon,
  ReceiptTextIcon,
  ScrollTextIcon,
  ShieldCheckIcon,
  TagsIcon,
  UsersIcon,
  WarehouseIcon,
} from "lucide-react";

import { hasPermission, type Permission } from "./permissions";

export type AdminNavItem = {
  label: string;
  href: string;
  /** Shown only to users holding this permission. */
  permission: Permission;
  Icon: LucideIcon;
};

/**
 * The admin navigation. A later page task registers its page by editing its
 * entry here; the sidebar, the drawer and the permission filtering all read
 * this list.
 */
export const ADMIN_NAV_ITEMS: readonly AdminNavItem[] = [
  {
    label: "Dashboard",
    href: "/admin",
    permission: "dashboard.read",
    Icon: LayoutDashboardIcon,
  },
  {
    label: "Analytics",
    href: "/admin/analytics",
    permission: "dashboard.read",
    Icon: ChartColumnIcon,
  },
  {
    label: "Products",
    href: "/admin/products",
    permission: "catalog.read",
    Icon: PackageIcon,
  },
  {
    label: "Categories",
    href: "/admin/categories",
    permission: "catalog.read",
    Icon: TagsIcon,
  },
  {
    label: "Inventory",
    href: "/admin/inventory",
    permission: "inventory.read",
    Icon: WarehouseIcon,
  },
  {
    label: "Orders",
    href: "/admin/orders",
    permission: "orders.read",
    Icon: ReceiptTextIcon,
  },
  {
    label: "Customers",
    href: "/admin/customers",
    permission: "customers.read",
    Icon: UsersIcon,
  },
  {
    label: "Audit",
    href: "/admin/audit",
    permission: "audit.read",
    Icon: ScrollTextIcon,
  },
  {
    label: "Roles",
    href: "/admin/roles",
    permission: "roles.manage",
    Icon: ShieldCheckIcon,
  },
];

export function visibleNavItems(
  permissions: readonly string[],
): AdminNavItem[] {
  return ADMIN_NAV_ITEMS.filter((item) =>
    hasPermission(permissions, item.permission),
  );
}

/** The dashboard matches exactly; other items match their sub-routes too. */
export function isNavActive(
  item: AdminNavItem,
  pathname: string | null,
): boolean {
  if (pathname === null) return false;
  if (item.href === "/admin") return pathname === "/admin";
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}
