import { Card } from "@astryxdesign/core/Card";
import { Text } from "@astryxdesign/core/Text";
import Link from "next/link";

import { CategoryArt } from "@/components/catalog/category-art";
import type { CategoryNode } from "@/lib/api/models";
import { categoryTint } from "@/lib/catalog/category-tint";

export function CategoryGrid({
  categories,
}: {
  categories: readonly CategoryNode[];
}) {
  return (
    <ul className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
      {categories.map((category) => (
        <li key={category.slug}>
          <Card
            variant={categoryTint(category.slug)}
            padding={4}
            height="100%"
            className="group relative flex min-h-40 flex-col justify-between overflow-hidden has-[a:focus-visible]:ring-3 has-[a:focus-visible]:ring-ring sm:min-h-52"
          >
            <Link
              href={`/c/${encodeURIComponent(category.slug)}`}
              className="outline-none after:absolute after:inset-0"
            >
              <Text
                weight="semibold"
                display="block"
                className="group-hover:underline"
              >
                {category.name}
              </Text>
              <Text
                type="supporting"
                color="secondary"
                display="block"
                className="mt-0.5 hidden sm:line-clamp-2"
              >
                {category.children.map((child) => child.name).join(", ")}
              </Text>
            </Link>
            <CategoryArt
              slug={category.slug}
              // The drawing has a margin of its own; pull the frame into the corner.
              // Clicks go through to the link that covers the card.
              className="pointer-events-none -mr-6 -mb-5 h-28 w-auto max-w-none self-end transition-transform duration-300 ease-out group-hover:-translate-y-1 sm:-mr-7 sm:-mb-6 sm:h-36"
            />
          </Card>
        </li>
      ))}
    </ul>
  );
}
