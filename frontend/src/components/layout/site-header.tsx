import Link from "next/link";
import { Suspense, type ReactNode } from "react";

import type { CategoryNode } from "@/lib/api/models";

import { CategoryMenu } from "./category-menu";
import { MobileNav } from "./mobile-nav";
import { NavList, NavListView } from "./nav-list";
import { SearchForm } from "./search-form";
import { ThemeToggle } from "./theme-toggle";

type SiteHeaderProps = {
  /** Top-level category tree; omitted when it could not be loaded. */
  categories?: readonly CategoryNode[];
  /** Session-dependent area (sign in links or the account menu). */
  account?: ReactNode;
  /** Cart link with the item count. */
  cart?: ReactNode;
  /** Public flag `ai_assistant`: shows the "AI assistant" navigation item. */
  assistantEnabled?: boolean;
};

export function SiteHeader({
  categories = [],
  account,
  cart,
  assistantEnabled = false,
}: SiteHeaderProps) {
  return (
    <header className="sticky top-0 z-40 border-b bg-background/85 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-2 gap-y-2 px-4 py-2 sm:px-6 md:h-16 md:flex-nowrap md:py-0">
        <MobileNav
          categories={categories}
          assistantEnabled={assistantEnabled}
        />
        <Link
          href="/"
          className="rounded-lg px-2 py-1 text-lg font-semibold tracking-tight"
        >
          eShop_AI
        </Link>
        <nav aria-label="Primary" className="ml-2 hidden items-center lg:flex">
          {categories.length > 0 ? (
            <CategoryMenu categories={categories} />
          ) : null}
          <Suspense
            fallback={
              <NavListView
                orientation="horizontal"
                pathname={null}
                assistantEnabled={assistantEnabled}
              />
            }
          >
            <NavList
              orientation="horizontal"
              assistantEnabled={assistantEnabled}
            />
          </Suspense>
        </nav>
        <SearchForm className="order-last w-full md:order-none md:ml-auto md:max-w-xs md:flex-1" />
        <div className="ml-auto flex items-center gap-1 md:ml-0">
          {cart}
          {account}
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
