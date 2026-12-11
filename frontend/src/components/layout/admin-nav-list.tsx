import Link from "next/link";

import { isNavActive, visibleNavItems } from "@/lib/admin/nav";
import { cn } from "@/lib/utils";

type AdminNavListProps = {
  /** Permissions from the session; only matching items render. */
  permissions: readonly string[];
  pathname: string | null;
  /** Icon-only presentation; the label stays available to assistive tech. */
  collapsed?: boolean;
  onNavigate?: () => void;
};

/** The permission-filtered admin links (used by the sidebar and the drawer). */
export function AdminNavList({
  permissions,
  pathname,
  collapsed = false,
  onNavigate,
}: AdminNavListProps) {
  return (
    <ul className="flex flex-col gap-1">
      {visibleNavItems(permissions).map((item) => (
        <li key={item.href}>
          <Link
            href={item.href}
            onClick={onNavigate}
            title={collapsed ? item.label : undefined}
            aria-current={isNavActive(item, pathname) ? "page" : undefined}
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-muted-foreground transition-colors outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 aria-[current=page]:bg-accent aria-[current=page]:font-semibold aria-[current=page]:text-accent-foreground",
              collapsed && "justify-center px-2",
            )}
          >
            <item.Icon className="size-4 shrink-0" aria-hidden="true" />
            <span className={cn(collapsed && "sr-only")}>{item.label}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
