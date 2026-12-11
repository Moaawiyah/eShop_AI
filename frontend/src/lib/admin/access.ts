import "server-only";

import { redirect } from "next/navigation";

import { getSession } from "@/lib/auth/session";

export type AdminAccess = {
  displayName: string;
  permissions: readonly string[];
};

/** Where an anonymous visitor returns after signing in. */
export const ADMIN_HOME = "/admin";

/**
 * Redirects anonymous visitors to sign-in (returning to the admin home) and
 * returns the signed-in user's permissions, which are empty for customers.
 * UX only: every admin API call is authorized again by the backend.
 */
export async function loadAdminAccess(): Promise<AdminAccess> {
  const session = await getSession();
  if (!session.authenticated || !session.user) {
    redirect(`/sign-in?next=${encodeURIComponent(ADMIN_HOME)}`);
  }
  return {
    displayName: session.user.display_name,
    permissions: session.permissions ?? [],
  };
}
