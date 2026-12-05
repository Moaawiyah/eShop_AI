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
};

export function ProductGrid({
  products,
  label,
  wide,
  topLevel,
}: ProductGridProps) {
  return (
    <ul
      aria-label={label}
      className={cn(
        "grid grid-cols-2 gap-3 sm:gap-5 lg:grid-cols-3",
        wide ? "xl:grid-cols-4" : "",
      )}
    >
      {products.map((product) => (
        <li key={product.slug} className="flex">
          <ProductCard
            product={product}
            topCategory={topLevel?.[product.category.slug]}
          />
        </li>
      ))}
    </ul>
  );
}
