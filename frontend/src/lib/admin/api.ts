import { browserApi } from "@/lib/api/browser-client";
import type { AdminUser } from "@/lib/api/models";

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
