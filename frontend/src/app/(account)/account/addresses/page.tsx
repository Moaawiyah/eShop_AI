import type { Metadata } from "next";
import { Suspense } from "react";

import { forCustomer } from "@/components/account/staff-account-notice";
import { AddressManager } from "@/components/account/address-manager";
import { PageSkeleton } from "@/components/layout/page-skeleton";
import { requireCustomer } from "@/lib/auth/require-customer";
import { fetchAddresses } from "@/lib/commerce/server";

export const metadata: Metadata = { title: "Your addresses" };

async function AddressesContent() {
  await requireCustomer("/account/addresses");
  return forCustomer(fetchAddresses, ({ items }) => (
    <AddressManager initial={items} />
  ));
}

export default function AddressesPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <h1 className="mb-6 text-title font-semibold">Your addresses</h1>
      <Suspense fallback={<PageSkeleton />}>
        <AddressesContent />
      </Suspense>
    </div>
  );
}
