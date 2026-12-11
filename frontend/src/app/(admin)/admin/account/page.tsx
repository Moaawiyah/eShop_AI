import type { Metadata } from "next";

import { PageHeader } from "@/components/admin/page-header";
import { ChangePasswordForm } from "@/components/auth/change-password-form";
import { MfaPanel } from "@/components/auth/mfa-panel";
import { SessionManager } from "@/components/auth/session-manager";

export const metadata: Metadata = { title: "My account · Admin" };

/**
 * Staff cannot use the customer account pages, so password and session
 * management live here. No permission is required beyond a back-office role
 * (the admin layout already refuses everyone else); the backend scopes every
 * call to the caller's own account.
 */
export default function AdminAccountPage() {
  return (
    <>
      <PageHeader title="My account">
        Manage your password, two-factor authentication and the sessions signed
        in to your account.
      </PageHeader>
      <section aria-labelledby="password-heading" className="mb-10">
        <h2 id="password-heading" className="mb-4 text-lg font-semibold">
          Change password
        </h2>
        <ChangePasswordForm />
      </section>
      <section aria-labelledby="mfa-heading" className="mb-10 max-w-2xl">
        <h2 id="mfa-heading" className="mb-4 text-lg font-semibold">
          Two-factor authentication
        </h2>
        <MfaPanel />
      </section>
      <section aria-labelledby="sessions-heading" className="max-w-2xl">
        <h2 id="sessions-heading" className="mb-4 text-lg font-semibold">
          Sessions
        </h2>
        <SessionManager signInPath="/sign-in?next=/admin/account" />
      </section>
    </>
  );
}
