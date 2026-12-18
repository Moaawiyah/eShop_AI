"use client";

import { pluralize } from "@/lib/format/plural";
import Link from "next/link";

import { Button } from "@/components/ui/button";

import { useCompare } from "./compare-provider";

type CompareMessageProps = {
  title: string;
  children: React.ReactNode;
  /** Offer the session's current selection as a way forward. */
  offerSession?: boolean;
};

/** Empty/invalid comparison panel; never exposes internal details. */
export function CompareMessage({
  title,
  children,
  offerSession,
}: CompareMessageProps) {
  const { items } = useCompare();
  const slugs = items.map((item) => encodeURIComponent(item.slug)).join(",");
  return (
    <section
      role="alert"
      className="rounded-2xl border border-dashed bg-card px-6 py-14 text-center"
    >
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mx-auto mt-2 max-w-md text-muted-foreground">
        {children}
      </div>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        {offerSession && items.length > 0 ? (
          <Button asChild>
            <Link href={`/compare?products=${slugs}`}>
              Compare your {items.length} selected{" "}
              {pluralize(items.length, "product")}
            </Link>
          </Button>
        ) : null}
        <Button asChild variant="outline">
          <Link href="/">Browse products</Link>
        </Button>
      </div>
    </section>
  );
}
