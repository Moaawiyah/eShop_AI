import type { Session } from "@/lib/api/models";

/** Permission names as returned by `GET /api/v1/auth/session` (SECURITY.md 7.1). */
export type Permission =
  | "catalog.read"
  | "catalog.write"
  | "inventory.read"
  | "inventory.write"
  | "orders.read"
  | "orders.write"
  | "customers.read"
  | "customers.write"
  | "audit.read"
  | "roles.manage"
  | "dashboard.read";

/** The only back-office role that exists until SHOP-049. */
export const ADMIN_ROLE = "administrator";

/**
 * Rendering helpers only. The backend authorizes every request; a wrong
 * answer here can hide or show a link, never grant access.
 */
export function hasPermission(
  permissions: readonly string[],
  permission: Permission,
): boolean {
  return permissions.includes(permission);
}

/** A back-office account (it cannot use the cart or checkout). */
export function isStaff(session: Session | null): boolean {
  return (
    session?.authenticated === true &&
    ((session.roles?.length ?? 0) > 0 || (session.permissions?.length ?? 0) > 0)
  );
}
