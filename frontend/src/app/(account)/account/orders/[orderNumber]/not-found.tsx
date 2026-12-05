import type { Metadata } from "next";
import Link from "next/link";

import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Order not found" };

export default function OrderNotFound() {
  return (
    <section className="mx-auto max-w-2xl px-4 py-24 text-center sm:px-6">
      <p className="text-sm font-semibold text-primary">404</p>
      <h1 className="mt-2 text-title font-semibold">Order not found</h1>
      <p className="mt-4 text-muted-foreground">
        We could not find that order in your account.
      </p>
      <Button asChild className="mt-8">
        <Link href="/account/orders">Back to your orders</Link>
      </Button>
    </section>
  );
}
