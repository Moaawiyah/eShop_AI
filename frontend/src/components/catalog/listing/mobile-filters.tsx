"use client";

import { SlidersHorizontalIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import type { Facets } from "@/lib/api/models";
import {
  activeFilterCount,
  type ListingRoute,
  type ListingState,
} from "@/lib/catalog/listing-state";

import { FilterPanel } from "./filter-panel";

type MobileFiltersProps = {
  route: ListingRoute;
  state: ListingState;
  facets: Facets;
};

/** Filters in a drawer below the `lg` breakpoint. */
export function MobileFilters(props: MobileFiltersProps) {
  const count = activeFilterCount(props.state);
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button variant="outline" size="lg" className="lg:hidden">
          <SlidersHorizontalIcon aria-hidden="true" />
          Filters{count > 0 ? ` (${count})` : ""}
        </Button>
      </SheetTrigger>
      <SheetContent side="left" className="overflow-y-auto">
        <SheetHeader>
          <SheetTitle>Filters</SheetTitle>
          <SheetDescription className="sr-only">
            Narrow the products shown. Results update as you choose.
          </SheetDescription>
        </SheetHeader>
        <div className="px-4">
          <FilterPanel {...props} />
        </div>
        <SheetFooter>
          <SheetClose asChild>
            <Button size="lg" className="h-10">
              Show results
            </Button>
          </SheetClose>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
