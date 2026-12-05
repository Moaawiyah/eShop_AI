import Link from "next/link";

import type { CategoryNode } from "@/lib/api/models";

const LINK = "block rounded-lg px-3 py-2 text-sm hover:bg-muted";

type CategoryNavListProps = {
  categories: readonly CategoryNode[];
  onNavigate?: () => void;
};

/** Mobile category navigation: top-level categories with their children. */
export function CategoryNavList({
  categories,
  onNavigate,
}: CategoryNavListProps) {
  if (categories.length === 0) return null;
  return (
    <section aria-labelledby="mobile-categories-heading" className="mt-4">
      <h2
        id="mobile-categories-heading"
        className="px-3 text-xs font-semibold tracking-wide text-muted-foreground uppercase"
      >
        Categories
      </h2>
      <ul className="mt-1">
        {categories.map((category) => (
          <li key={category.slug}>
            <Link
              href={`/c/${encodeURIComponent(category.slug)}`}
              onClick={onNavigate}
              className={`${LINK} font-medium`}
            >
              {category.name}
            </Link>
            {category.children.length > 0 ? (
              <ul className="ml-3 border-l pl-2">
                {category.children.map((child) => (
                  <li key={child.slug}>
                    <Link
                      href={`/c/${encodeURIComponent(child.slug)}`}
                      onClick={onNavigate}
                      className={`${LINK} text-muted-foreground`}
                    >
                      {child.name}
                    </Link>
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
