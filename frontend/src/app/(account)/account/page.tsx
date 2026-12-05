import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { ChangePasswordForm } from "@/components/auth/change-password-form";
import { FormSkeleton } from "@/components/auth/form-skeleton";
import { getSession } from "@/lib/auth/session";

export const metadata: Metadata = { title: "Your account" };

async function AccountContent() {
  const session = await getSession();
  if (!session.authenticated || !session.user) {
    redirect("/sign-in?next=/account");
  }
  return (
    <>
      <h1 className="text-title font-semibold">Your account</h1>
      <section aria-labelledby="profile-heading" className="mt-8">
        <h2 id="profile-heading" className="text-lg font-semibold">
          Profile
        </h2>
        <dl className="mt-3 grid max-w-md gap-3 text-sm sm:grid-cols-[8rem_1fr]">
          <dt className="text-muted-foreground">Name</dt>
          <dd className="font-medium break-words">
            {session.user.display_name}
          </dd>
          <dt className="text-muted-foreground">Email</dt>
          <dd className="font-medium break-all">{session.user.email}</dd>
        </dl>
      </section>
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
