import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AdminPage } from "@/components/admin/admin-page";
import { MovementsView } from "@/components/admin/inventory/movements-view";
import { OpsFallback } from "@/components/admin/ops-fallback";
import { PageHeader } from "@/components/admin/page-header";
import { parseMovementsQuery } from "@/lib/admin/inventory-query";
import { loadResult, pageParam } from "@/lib/admin/load";
import { fetchProductMovements } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Product stock history · Admin" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;
type Params = Promise<{ productId: string }>;

async function HistoryContent({
  params,
  searchParams,
}: {
  params: Params;
  searchParams: SearchParams;
}) {
  const productId = pageParam((await params).productId);
  if (String(productId) !== (await params).productId) notFound();
  const query = parseMovementsQuery(await searchParams);
  const result = await loadResult(() =>
    fetchProductMovements(productId, query),
  );
  const product = result.ok ? result.data.items[0]?.product : undefined;
  return (
    <AdminPage permission="inventory.read">
      <PageHeader
        title={`Stock history: ${product?.name ?? `product ${productId}`}`}
      >
        Movements for this product, newest first. Times are UTC.{" "}
        <Link href="/admin/inventory" className="text-primary underline">
          Back to inventory
        </Link>
      </PageHeader>
      <MovementsView
        query={query}
        basePath={`/admin/inventory/${productId}`}
        perProduct
        result={result}
      />
    </AdminPage>
  );
}

export default function AdminProductHistoryPage({
  params,
  searchParams,
}: {
  params: Params;
  searchParams: SearchParams;
}) {
  return (
    <Suspense fallback={<OpsFallback />}>
      <HistoryContent params={params} searchParams={searchParams} />
    </Suspense>
  );
}
