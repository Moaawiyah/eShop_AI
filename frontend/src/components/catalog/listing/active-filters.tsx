import { XIcon } from "lucide-react";
import Link from "next/link";

import type { FilterChip } from "@/lib/catalog/chips";

type ActiveFiltersProps = {
  chips: readonly FilterChip[];
  clearAllHref: string;
};

/** Removable filter chips plus "Clear all"; plain links, no client state. */
export function ActiveFilters({ chips, clearAllHref }: ActiveFiltersProps) {
  if (chips.length === 0) return null;
  return (
    <section
      aria-label="Active filters"
      className="flex flex-wrap items-center gap-2"
    >
      <ul className="contents">
        {chips.map((chip) => (
          <li key={chip.id}>
            <Link
              href={chip.removeHref}
              aria-label={`Remove filter: ${chip.label}`}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-full border bg-secondary px-3 text-sm text-secondary-foreground hover:bg-accent"
            >
              {chip.label}
              <XIcon className="size-3.5" aria-hidden="true" />
            </Link>
          </li>
        ))}
      </ul>
      <Link
        href={clearAllHref}
        className="inline-flex min-h-8 items-center rounded-full px-3 text-sm font-medium text-primary underline-offset-4 hover:underline"
      >
        Clear all
      </Link>
    </section>
  );
}
