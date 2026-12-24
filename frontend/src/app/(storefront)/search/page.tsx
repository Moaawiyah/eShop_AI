import type { Metadata } from "next";

import { AskAssistantLink } from "@/components/assistant/ask-assistant-link";
import { Breadcrumbs } from "@/components/catalog/breadcrumbs";
import { ListingInvalid } from "@/components/catalog/listing/listing-invalid";
import { ListingMessage } from "@/components/catalog/listing/listing-message";
import { ListingRateLimited } from "@/components/catalog/listing/listing-rate-limited";
import { ListingView } from "@/components/catalog/listing/listing-view";
import {
  clearFilters,
  listingHref,
  parseListingState,
  type RawParams,
} from "@/lib/catalog/listing-state";
import { loadAssistantFlag } from "@/lib/assistant/flag";
import { getCatalogProfile } from "@/lib/config/server";
import { forProfile } from "@/lib/catalog/profile";
import { loadListing } from "@/lib/catalog/load";
import { fetchListing, loadTopLevelMap } from "@/lib/catalog/server";

type PageProps = { searchParams: Promise<RawParams> };

export async function generateMetadata({
  searchParams,
}: PageProps): Promise<Metadata> {
  const { q } = forProfile(
    parseListingState(await searchParams),
    getCatalogProfile(),
  );
  return { title: q === "" ? "Search" : `Search: ${q}` };
}

export default async function SearchPage({ searchParams }: PageProps) {
  const state = forProfile(
    parseListingState(await searchParams),
    getCatalogProfile(),
  );
  const route = { type: "search" } as const;
  if (state.q === "") {
    return (
      <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
        <h1 className="sr-only">Search</h1>
        <ListingMessage
          title="Search the catalog"
          action={{ href: "/", label: "Browse categories" }}
        >
          <p>Enter a product, brand or model in the search box above.</p>
        </ListingMessage>
      </div>
    );
  }
  // An unknown category in the URL is a bad filter here, not a missing page.
  const list = await loadListing(() => fetchListing(state));
  if (list.kind === "rate_limited") {
    return (
      <ListingRateLimited
        retryAfterSeconds={list.retryAfterSeconds}
        retryHref={listingHref(route, state)}
      />
    );
  }
  if (list.kind !== "ok") {
    return (
      <ListingInvalid
        searchHint
        clearAllHref={listingHref(route, clearFilters(state))}
      />
    );
  }
  return (
    <ListingView
      route={route}
      state={state}
      data={list.data}
      topLevel={await loadTopLevelMap()}
      breadcrumbs={<Breadcrumbs path={[]} current="Search results" />}
      heading={
        <>
          <h1 className="text-title font-semibold">Results for “{state.q}”</h1>
          {(await loadAssistantFlag()) === true ? <AskAssistantLink /> : null}
        </>
      }
    />
  );
}
