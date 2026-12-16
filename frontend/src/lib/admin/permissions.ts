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
  | "audit.read_own"
  | "roles.manage"
  | "dashboard.read"
  | "imports.read"
  | "imports.write"
  | "jobs.read"
  | "jobs.write"
  | "ops.read"
  | "ops.ai";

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

/** True when any of `required` is held (a route that several permissions open). */
export function hasAnyPermission(
  permissions: readonly string[],
  required: Permission | readonly Permission[],
): boolean {
  const list = typeof required === "string" ? [required] : required;
  return list.some((permission) => permissions.includes(permission));
}

/** Audit holders without `audit.read` see their own entries only. */
export function auditOwnOnly(permissions: readonly string[]): boolean {
  return !hasPermission(permissions, "audit.read");
}

/** A back-office account (it cannot use the cart or checkout). */
export function isStaff(session: Session | null): boolean {
  return (
    session?.authenticated === true &&
    ((session.roles?.length ?? 0) > 0 || (session.permissions?.length ?? 0) > 0)
  );
}
