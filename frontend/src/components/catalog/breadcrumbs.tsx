import { ChevronRightIcon } from "lucide-react";
import Link from "next/link";

import type { CategoryRef } from "@/lib/api/models";

type BreadcrumbsProps = {
  /** Category path from the top level; the last item is the current page. */
  path: readonly CategoryRef[];
  /** Optional trailing, non-link item (for example a product name). */
  current?: string;
};

export function Breadcrumbs({ path, current }: BreadcrumbsProps) {
  const items = [
    { label: "Home", href: "/" },
    ...path.map((item, index) => ({
      label: item.name,
      href:
        index === path.length - 1 && current === undefined
          ? null
          : `/c/${encodeURIComponent(item.slug)}`,
    })),
    ...(current === undefined ? [] : [{ label: current, href: null }]),
  ];
  return (
    <nav aria-label="Breadcrumb">
      <ol className="flex flex-wrap items-center gap-x-1 gap-y-1 text-sm text-muted-foreground">
        {items.map((item, index) => (
          <li
            key={`${item.label}-${index}`}
            className="flex items-center gap-1"
          >
            {index > 0 ? (
              <ChevronRightIcon className="size-3.5" aria-hidden="true" />
            ) : null}
            {item.href ? (
              <Link
                href={item.href}
                className="rounded-sm underline-offset-4 hover:text-foreground hover:underline"
              >
                {item.label}
              </Link>
            ) : (
              <span aria-current="page" className="font-medium text-foreground">
                {item.label}
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}
