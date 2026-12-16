"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

import { visibleNavItems } from "./nav-items";

type NavListViewProps = {
  orientation: "horizontal" | "vertical";
  /** Current path, or null while it is not known (the Suspense fallback). */
  pathname: string | null;
  /** Called after a link is activated (used to close the mobile menu). */
  onNavigate?: () => void;
  /** Public flag `ai_assistant`; the assistant item is hidden while it is off. */
  assistantEnabled?: boolean;
};

/** Reads the path at request time; render it inside a Suspense boundary. */
export function NavList(props: Omit<NavListViewProps, "pathname">) {
  return <NavListView {...props} pathname={usePathname()} />;
}

export function NavListView({
  orientation,
  pathname,
  onNavigate,
  assistantEnabled = false,
}: NavListViewProps) {
  return (
    <ul
      className={cn(
        "flex gap-1",
        orientation === "vertical" ? "flex-col" : "items-center",
      )}
    >
      {visibleNavItems(assistantEnabled).map((item) => (
        <li key={item.label}>
          <Link
            href={item.href}
            onClick={onNavigate}
            aria-current={pathname === item.href ? "page" : undefined}
            className="block rounded-lg px-3 py-2 text-sm font-medium transition-colors hover:bg-muted aria-[current=page]:font-semibold aria-[current=page]:text-primary"
          >
            {item.label}
          </Link>
        </li>
      ))}
    </ul>
  );
}
