import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { ProfileForm } from "@/components/account/profile-form";
import { StaffAccountNotice } from "@/components/account/staff-account-notice";
import { ChangePasswordForm } from "@/components/auth/change-password-form";
import { SessionManager } from "@/components/auth/session-manager";
import { FormSkeleton } from "@/components/forms/form-skeleton";
import { isStaff } from "@/lib/admin/permissions";
import type { SessionUser } from "@/lib/api/models";
import { getSession } from "@/lib/auth/session";

export const metadata: Metadata = { title: "Your account" };

const LINKS = [
  { href: "/account/orders", label: "Orders", hint: "Track and cancel orders" },
  {
    href: "/account/addresses",
    label: "Addresses",
    hint: "Saved shipping addresses",
  },
  { href: "/account/wishlist", label: "Wishlist", hint: "Products you saved" },
] as const;

function ShopperSections({ user }: { user: SessionUser }) {
  return (
    <>
      <nav aria-label="Account sections" className="mt-6">
        <ul className="grid gap-3 sm:grid-cols-3">
          {LINKS.map(({ href, label, hint }) => (
            <li key={href}>
              <Link
                href={href}
                className="block rounded-xl border bg-card p-4 hover:bg-muted"
              >
                <span className="block font-medium">{label}</span>
                <span className="block text-sm text-muted-foreground">
                  {hint}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <section aria-labelledby="profile-heading" className="mt-8">
        <h2 id="profile-heading" className="text-lg font-semibold">
          Profile
        </h2>
        <p className="mt-3 text-sm text-muted-foreground">
          Email:{" "}
          <span className="font-medium break-all text-foreground">
            {user.email}
          </span>
        </p>
        <div className="mt-4">
          <ProfileForm displayName={user.display_name} />
        </div>
      </section>
    </>
  );
}

async function AccountContent() {
  const session = await getSession();
  if (!session.authenticated || !session.user) {
    redirect("/sign-in?next=/account");
  }
  return (
    <>
      <h1 className="text-title font-semibold">Your account</h1>
      {isStaff(session) ? (
        // The server refuses shopping and profile features to these accounts.
        <div className="mt-6">
          <StaffAccountNotice />
        </div>
      ) : (
        <ShopperSections user={session.user} />
      )}
      <section
        aria-labelledby="password-heading"
        className="mt-10 border-t pt-8"
      >
        <h2 id="password-heading" className="text-lg font-semibold">
          Change password
        </h2>
        <p className="mt-1 mb-5 text-sm text-muted-foreground">
          Changing your password signs you out everywhere else.
        </p>
        <ChangePasswordForm />
      </section>
      <section
        aria-labelledby="sessions-heading"
        className="mt-10 border-t pt-8"
      >
        <h2 id="sessions-heading" className="text-lg font-semibold">
          Sessions
        </h2>
        <p className="mt-1 mb-5 text-sm text-muted-foreground">
          Browsers and devices signed in to your account. Sign out any you do
          not recognize.
        </p>
        <SessionManager signInPath="/sign-in?next=/account" />
      </section>
    </>
  );
}

export default function AccountPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-10 sm:px-6 sm:py-14">
      <Suspense fallback={<FormSkeleton fields={3} />}>
        <AccountContent />
      </Suspense>
    </div>
  );
}
