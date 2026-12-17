"use client";

import { MenuIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";

import type { CategoryNode } from "@/lib/api/models";

import { CategoryNavList } from "./category-nav-list";
import { NavList } from "./nav-list";

/** Navigation drawer shown below the `lg` breakpoint. */
export function MobileNav({
  categories = [],
  assistantEnabled = false,
}: {
  categories?: readonly CategoryNode[];
  assistantEnabled?: boolean;
}) {
  const [open, setOpen] = useState(false);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          size="icon-lg"
          className="lg:hidden"
          aria-label="Open menu"
        >
          <MenuIcon aria-hidden="true" />
        </Button>
      </SheetTrigger>
      <SheetContent side="left">
        <SheetHeader>
          <SheetTitle>Menu</SheetTitle>
          <SheetDescription className="sr-only">
            Site navigation
          </SheetDescription>
        </SheetHeader>
        <nav aria-label="Mobile" className="overflow-y-auto px-4 pb-6">
          <NavList
            orientation="vertical"
            assistantEnabled={assistantEnabled}
            onNavigate={() => setOpen(false)}
          />
          <CategoryNavList
            categories={categories}
            onNavigate={() => setOpen(false)}
          />
        </nav>
      </SheetContent>
    </Sheet>
  );
}
