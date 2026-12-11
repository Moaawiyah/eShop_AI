import Link from "next/link";
import { Suspense } from "react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { Session } from "@/lib/api/models";
import { isStaff } from "@/lib/admin/permissions";
import { getSession } from "@/lib/auth/session";

import { AccountMenu } from "./account-menu";

/** Pure view of the session state (testable without the server). */
export function AccountAreaView({ session }: { session: Session | null }) {
  if (session?.authenticated && session.user) {
    const staff = isStaff(session);
    return (
      <div className="flex items-center gap-1">
        {staff ? (
          <Button asChild variant="ghost" size="lg">
            <Link href="/admin">Admin</Link>
          </Button>
        ) : null}
        <AccountMenu displayName={session.user.display_name} staff={staff} />
      </div>
    );
  }
  return (
    <div className="flex items-center gap-1">
      <Button asChild variant="ghost" size="lg">
        <Link href="/sign-in">Sign in</Link>
      </Button>
      <Button asChild size="lg" className="hidden sm:inline-flex">
        <Link href="/register">Register</Link>
      </Button>
    </div>
  );
}

/** Reads the session with the request cookie; a failed read shows signed-out. */
async function SessionAccountArea() {
  let session: Session | null = null;
  try {
    session = await getSession();
  } catch {
    session = null;
  }
  return <AccountAreaView session={session} />;
}

/** Dynamic (cookie-dependent) header slot, streamed behind a skeleton. */
export function AccountArea() {
  return (
    <Suspense fallback={<AccountAreaFallback />}>
      <SessionAccountArea />
    </Suspense>
  );
}

export function AccountAreaFallback() {
  return <Skeleton className="h-8 w-20" aria-hidden="true" />;
}
