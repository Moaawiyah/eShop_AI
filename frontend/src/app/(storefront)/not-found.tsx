import type { Metadata } from "next";
import Link from "next/link";

import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Page not found" };

/** Rendered inside the storefront layout, so the header navigation stays. */
export default function StorefrontNotFound() {
  return (
    <section className="mx-auto max-w-2xl px-4 py-24 text-center sm:px-6">
      <p className="text-sm font-semibold text-primary">404</p>
      <h1 className="mt-2 text-title font-semibold">Page not found</h1>
      <p className="mt-4 text-muted-foreground">
        We could not find that page. It may have moved, or the product or
        category no longer exists.
      </p>
      <Button asChild className="mt-8">
        <Link href="/">Back to home</Link>
      </Button>
    </section>
  );
}
