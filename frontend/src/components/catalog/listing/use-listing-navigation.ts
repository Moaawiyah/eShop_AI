"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import {
  listingHref,
  type ListingRoute,
  type ListingState,
} from "@/lib/catalog/listing-state";

/** Moves the URL to a new listing state; the server re-renders the results. */
export function useListingNavigation(route: ListingRoute) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const go = (next: ListingState) => {
    startTransition(() => {
      router.push(listingHref(route, next), { scroll: false });
    });
  };
  return { go, pending };
}
