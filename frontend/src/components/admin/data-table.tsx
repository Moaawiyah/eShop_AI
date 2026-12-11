import Link from "next/link";
import type { ReactNode } from "react";

/** Scrollable, focusable, labelled region around an admin table. */
export function TableRegion({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label={label}
      className="relative overflow-x-auto rounded-2xl border bg-card"
    >
      <table className="w-full min-w-xl text-left text-sm">
        <caption className="sr-only">{label}</caption>
        {children}
      </table>
    </div>
  );
}

export function TableHead({ columns }: { columns: readonly string[] }) {
  return (
    <thead className="border-b text-muted-foreground">
      <tr>
        {columns.map((name) => (
          <th key={name} scope="col" className="px-4 py-3 font-medium">
            {name}
          </th>
        ))}
      </tr>
    </thead>
  );
}

/** Quick-filter links (a link group with the current one marked). */
export function QuickFilters({
  label,
  items,
}: {
  label: string;
  items: readonly { label: string; href: string; current: boolean }[];
}) {
  return (
    <nav aria-label={label} className="mb-4 flex flex-wrap gap-2">
      {items.map((item) => (
        <Link
          key={item.label}
          href={item.href}
          aria-current={item.current ? "true" : undefined}
          className={
            item.current
              ? "rounded-full border border-primary bg-primary px-3 py-1 text-sm font-medium text-primary-foreground"
              : "rounded-full border px-3 py-1 text-sm font-medium hover:bg-muted"
          }
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
