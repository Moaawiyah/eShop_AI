import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Breadcrumbs } from "@/components/catalog/breadcrumbs";
import { ListingInvalid } from "@/components/catalog/listing/listing-invalid";
import { ListingView } from "@/components/catalog/listing/listing-view";
import {
  clearFilters,
  listingHref,
  parseListingState,
  type RawParams,
} from "@/lib/catalog/listing-state";
import { load } from "@/lib/catalog/load";
import { isValidSlug } from "@/lib/catalog/slug";
import {
  fetchCategory,
  fetchListing,
  loadTopLevelMap,
} from "@/lib/catalog/server";

type PageProps = {
  params: Promise<{ slug: string }>;
  searchParams: Promise<RawParams>;
};

export async function generateMetadata({
  params,
}: Pick<PageProps, "params">): Promise<Metadata> {
  const { slug } = await params;
  if (!isValidSlug(slug)) return { title: "Category" };
  const category = await load(() => fetchCategory(slug)).catch(() => null);
  return {
    title: category?.kind === "ok" ? category.data.name : "Category",
  };
}

export default async function CategoryPage({
  params,
  searchParams,
}: PageProps) {
  const { slug } = await params;
  if (!isValidSlug(slug)) notFound();
  const state = { ...parseListingState(await searchParams), category: slug };
  const [category, list] = await Promise.all([
    load(() => fetchCategory(slug)),
    load(() => fetchListing(state)),
  ]);
  if (category.kind !== "ok" || list.kind === "not_found") notFound();
  const route = { type: "category", slug } as const;
  if (list.kind === "invalid") {
    return (
      <ListingInvalid clearAllHref={listingHref(route, clearFilters(state))} />
    );
  }
  return (
    <ListingView
      route={route}
      state={state}
      data={list.data}
      topLevel={await loadTopLevelMap()}
      breadcrumbs={<Breadcrumbs path={category.data.path} />}
      heading={
        <h1 className="text-title font-semibold">{category.data.name}</h1>
      }
    />
  );
}
