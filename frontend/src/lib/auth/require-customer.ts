import "server-only";

import { redirect } from "next/navigation";

import type { SessionUser } from "@/lib/api/models";

import { getSession } from "./session";

/**
 * Redirects to sign-in (returning to `next`) unless a customer is signed in.
 * This only reflects the session: the backend enforces authorization.
 */
export async function requireCustomer(next: string): Promise<SessionUser> {
  const session = await getSession();
  if (!session.authenticated || !session.user) {
    redirect(`/sign-in?next=${encodeURIComponent(next)}`);
  }
  return session.user;
}
