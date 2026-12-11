"use client";

import {
  ChevronsLeftIcon,
  ChevronsRightIcon,
  MenuIcon,
  StoreIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { ReauthProvider } from "@/components/auth/reauth-provider";
import { cn } from "@/lib/utils";

import { AccountMenu } from "./account-menu";
import { AdminNavList } from "./admin-nav-list";
import { SkipLink } from "./skip-link";
import { ThemeToggle } from "./theme-toggle";

const SIDEBAR_ID = "admin-sidebar";

type AdminShellProps = {
  permissions: readonly string[];
  displayName: string;
  children: ReactNode;
};

/**
 * Back-office chrome: collapsible sidebar from `lg`, a drawer below it, a
 * skip link and the theme toggle. It only reflects the permissions it is
 * given; the backend authorizes every request.
 */
export function AdminShell({
  permissions,
  displayName,
  children,
}: AdminShellProps) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const ToggleIcon = collapsed ? ChevronsRightIcon : ChevronsLeftIcon;

  return (
    <div className="flex min-h-dvh">
      <SkipLink />
      <aside
        id={SIDEBAR_ID}
        data-collapsed={collapsed}
        className={cn(
          "sticky top-0 hidden h-dvh shrink-0 flex-col border-r bg-card transition-[width] motion-reduce:transition-none lg:flex",
          collapsed ? "w-16" : "w-60",
        )}
      >
        <div className="flex h-14 items-center px-4 text-lg font-semibold tracking-tight">
          {collapsed ? <span aria-hidden="true">e</span> : null}
          <span className={cn(collapsed && "sr-only")}>eShop_AI Admin</span>
        </div>
        <nav aria-label="Admin" className="flex-1 overflow-y-auto px-2 py-2">
          <AdminNavList
            permissions={permissions}
            pathname={pathname}
            collapsed={collapsed}
          />
        </nav>
        <div className="border-t p-2">
          <Button
            type="button"
            variant="ghost"
            size="lg"
            className="w-full justify-start"
            aria-expanded={!collapsed}
            aria-controls={SIDEBAR_ID}
            onClick={() => setCollapsed((value) => !value)}
          >
            <ToggleIcon aria-hidden="true" />
            <span className={cn(collapsed && "sr-only")}>
              {collapsed ? "Expand sidebar" : "Collapse sidebar"}
            </span>
          </Button>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-40 flex h-14 items-center gap-2 border-b bg-background/85 px-4 backdrop-blur">
          <Sheet open={drawerOpen} onOpenChange={setDrawerOpen}>
            <SheetTrigger asChild>
              <Button
                variant="ghost"
                size="icon-lg"
                className="lg:hidden"
                aria-label="Open admin menu"
              >
                <MenuIcon aria-hidden="true" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left">
              <SheetHeader>
                <SheetTitle>eShop_AI Admin</SheetTitle>
                <SheetDescription className="sr-only">
                  Admin navigation
                </SheetDescription>
              </SheetHeader>
              <nav aria-label="Admin mobile" className="px-4 pb-6">
                <AdminNavList
                  permissions={permissions}
                  pathname={pathname}
                  onNavigate={() => setDrawerOpen(false)}
                />
              </nav>
            </SheetContent>
          </Sheet>
          <div className="ml-auto flex items-center gap-1">
            <Button asChild variant="ghost" size="lg">
              <Link href="/">
                <StoreIcon aria-hidden="true" />
                <span className="hidden sm:inline">View store</span>
                <span className="sr-only sm:hidden">View store</span>
              </Link>
            </Button>
            <AccountMenu displayName={displayName} staff />
            <ThemeToggle />
          </div>
        </header>
        <main
          id="main-content"
          tabIndex={-1}
          className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 outline-none sm:px-6"
        >
          <ReauthProvider>{children}</ReauthProvider>
        </main>
      </div>
    </div>
  );
}
