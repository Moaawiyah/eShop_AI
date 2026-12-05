import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

type ListingMessageProps = {
  title: string;
  children: ReactNode;
  action?: { href: string; label: string };
  /** Errors are announced; empty states are plain content. */
  tone?: "empty" | "error";
};

/** Shared empty and error panel for listings. Never shows internal details. */
export function ListingMessage({
  title,
  children,
  action,
  tone = "empty",
}: ListingMessageProps) {
  return (
    <section
      role={tone === "error" ? "alert" : undefined}
      className="rounded-2xl border border-dashed bg-card px-6 py-14 text-center"
    >
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mx-auto mt-2 max-w-md text-muted-foreground">
        {children}
      </div>
      {action ? (
        <Button asChild className="mt-6" variant="outline" size="lg">
          <Link href={action.href}>{action.label}</Link>
        </Button>
      ) : null}
    </section>
  );
}
