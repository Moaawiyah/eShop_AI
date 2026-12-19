import type { CategoryRef, ProductSummary } from "@/lib/api/models";
import { cn } from "@/lib/utils";

import { ProductCard } from "./product-card";

type ProductGridProps = {
  products: readonly ProductSummary[];
  label: string;
  /** Columns at the widest breakpoint. */
  wide?: boolean;
  /** Leaf category slug to top-level category, enabling compare toggles. */
  topLevel?: Readonly<Record<string, CategoryRef>>;
  /** How many leading cards sit above the fold and load their image eagerly. */
  eagerImages?: number;
};

export function ProductGrid({
  products,
  label,
  wide,
  topLevel,
  eagerImages = 0,
}: ProductGridProps) {
  return (
    <ul
      aria-label={label}
      className={cn(
        "grid grid-cols-2 gap-x-3 gap-y-8 sm:gap-x-5 sm:gap-y-10 lg:grid-cols-3",
        wide ? "xl:grid-cols-4" : "",
      )}
    >
      {products.map((product, index) => (
        <li key={product.slug} className="flex">
          <ProductCard
            product={product}
            topCategory={topLevel?.[product.category.slug]}
            priorityImage={index < eagerImages}
          />
        </li>
      ))}
    </ul>
  );
}
