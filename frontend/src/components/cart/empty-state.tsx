import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

/** Shared empty state for cart, wishlist and orders. */
export function EmptyState({
  title,
  children,
  actionHref = "/",
  actionLabel = "Continue shopping",
}: {
  title: string;
  children: ReactNode;
  actionHref?: string;
  actionLabel?: string;
}) {
  return (
    <div className="rounded-2xl border border-dashed bg-card px-6 py-12 text-center">
      <h2 className="text-lg font-semibold">{title}</h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
        {children}
      </p>
      <Button asChild size="lg" className="mt-5 h-10">
        <Link href={actionHref}>{actionLabel}</Link>
      </Button>
    </div>
  );
}
