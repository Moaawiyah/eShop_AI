import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { InventoryView } from "@/components/admin/inventory/inventory-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import { parseInventoryQuery } from "@/lib/admin/inventory-query";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import { fetchInventory } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Inventory · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function InventoryContent({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  const query = parseInventoryQuery(await searchParams);
  const access = await loadAdminAccess();
  return (
    <AdminPage permission="inventory.read">
      <PageHeader title="Inventory">
        Stock on hand per product. Low and out-of-stock items are listed first
        by default.{" "}
        <Link
          href="/admin/inventory/movements"
          className="text-primary underline"
        >
          All stock movements
        </Link>
      </PageHeader>
      <InventoryView
        query={query}
        canWrite={hasPermission(access.permissions, "inventory.write")}
        result={await loadResult(() => fetchInventory(query))}
      />
    </AdminPage>
  );
}

export default function AdminInventoryPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <InventoryContent searchParams={searchParams} />
    </Suspense>
  );
}
