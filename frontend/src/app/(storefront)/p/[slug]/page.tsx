import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ProductDetailView } from "@/components/product/product-detail-view";
import { load } from "@/lib/catalog/load";
import { fetchProduct } from "@/lib/catalog/server";
import { isValidSlug } from "@/lib/catalog/slug";

type PageProps = { params: Promise<{ slug: string }> };

export async function generateMetadata({
  params,
}: PageProps): Promise<Metadata> {
  const { slug } = await params;
  if (!isValidSlug(slug)) return { title: "Product" };
  const result = await load(() => fetchProduct(slug)).catch(() => null);
  return { title: result?.kind === "ok" ? result.data.name : "Product" };
}

export default async function ProductPage({ params }: PageProps) {
  const { slug } = await params;
  if (!isValidSlug(slug)) notFound();
  const result = await load(() => fetchProduct(slug));
  if (result.kind !== "ok") notFound();
  return <ProductDetailView product={result.data} />;
}
