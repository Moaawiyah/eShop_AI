import Link from "next/link";

import { Button } from "@/components/ui/button";

/**
 * Shown to signed-in users who lack the back-office permission. The backend
 * refuses their requests anyway; this only explains it.
 */
export function NotAuthorized({
  homeHref = "/",
  homeLabel = "Back to the store",
}: {
  homeHref?: string;
  homeLabel?: string;
}) {
  return (
    <section className="mx-auto max-w-xl px-4 py-24 text-center sm:px-6">
      <p className="text-sm font-medium text-muted-foreground">Error 403</p>
      <h1 className="mt-2 text-title font-semibold">Not authorized</h1>
      <p className="mt-4 text-muted-foreground">
        Your account does not have permission to view this page.
      </p>
      <Button asChild size="lg" className="mt-8 h-10">
        <Link href={homeHref}>{homeLabel}</Link>
      </Button>
    </section>
  );
}
