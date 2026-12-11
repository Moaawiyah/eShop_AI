import type { ReactNode } from "react";

import { loadAdminAccess } from "@/lib/admin/access";
import { hasAnyPermission, type Permission } from "@/lib/admin/permissions";

import { NotAuthorized } from "./not-authorized";

/**
 * Wraps an admin page: renders `children` only when the user's permissions
 * include `permission`, otherwise the 403 view. Server component; place it
 * inside a Suspense boundary (the layout provides one). UX only: the page's
 * data calls are authorized again by the backend.
 */
export async function AdminPage({
  permission,
  children,
}: {
  permission: Permission | readonly Permission[];
  children: ReactNode;
}) {
  const access = await loadAdminAccess();
  if (!hasAnyPermission(access.permissions, permission)) {
    return (
      <NotAuthorized homeHref="/admin" homeLabel="Back to the dashboard" />
    );
  }
  return <>{children}</>;
}
