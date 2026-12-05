import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import Link from "next/link";

import { cn } from "@/lib/utils";

type PaginationProps = {
  page: number;
  totalPages: number;
  hrefFor: (page: number) => string;
};

/** Page numbers to show: first, last and a window around the current page. */
export function pageWindow(page: number, total: number): (number | "gap")[] {
  const wanted = new Set(
    [1, total, page - 1, page, page + 1].filter((p) => p >= 1 && p <= total),
  );
  const pages = [...wanted].sort((a, b) => a - b);
  return pages.flatMap((p, index) => {
    const previous = pages[index - 1];
    return previous !== undefined && p - previous > 1
      ? ["gap" as const, p]
      : [p];
  });
}

const LINK =
  "inline-flex h-9 min-w-9 items-center justify-center gap-1 rounded-lg border px-3 text-sm font-medium hover:bg-muted";

export function Pagination({ page, totalPages, hrefFor }: PaginationProps) {
  if (totalPages <= 1) return null;
  return (
    <nav aria-label="Pagination" className="mt-10">
      <ul className="flex flex-wrap items-center justify-center gap-2">
        <li>
          {page > 1 ? (
            <Link href={hrefFor(page - 1)} rel="prev" className={LINK}>
              <ChevronLeftIcon className="size-4" aria-hidden="true" />
              Previous
            </Link>
          ) : null}
        </li>
        {pageWindow(page, totalPages).map((item, index) =>
          item === "gap" ? (
            <li key={`gap-${index}`} aria-hidden="true" className="px-1">
              …
            </li>
          ) : (
            <li key={item}>
              <Link
                href={hrefFor(item)}
                aria-label={`Page ${item}`}
                aria-current={item === page ? "page" : undefined}
                className={cn(
                  LINK,
                  item === page &&
                    "border-primary bg-primary text-primary-foreground hover:bg-primary",
                )}
              >
                {item}
              </Link>
            </li>
          ),
        )}
        <li>
          {page < totalPages ? (
            <Link href={hrefFor(page + 1)} rel="next" className={LINK}>
              Next
              <ChevronRightIcon className="size-4" aria-hidden="true" />
            </Link>
          ) : null}
        </li>
      </ul>
    </nav>
  );
}
