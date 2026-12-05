import type { ReactNode } from "react";

import { ProductGrid } from "@/components/catalog/product-grid";
import type {
  CategoryNode,
  CategoryRef,
  ProductSummary,
} from "@/lib/api/models";

import { CategoryGrid } from "./category-grid";

type SectionProps = { id: string; title: string; children: ReactNode };

function Section({ id, title, children }: SectionProps) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-heading`}
      className="mx-auto max-w-6xl scroll-mt-20 px-4 py-12 sm:px-6"
    >
      <h2 id={`${id}-heading`} className="mb-8 text-title font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Unavailable({ what }: { what: string }) {
  return (
    <p
      role="alert"
      className="rounded-2xl border border-dashed bg-card px-6 py-10 text-center text-muted-foreground"
    >
      {what} could not be loaded right now. Please refresh the page to try
      again.
    </p>
  );
}

/** `null` means the read failed; an empty list means there is nothing to show. */
export function CategoriesSection({
  categories,
}: {
  categories: readonly CategoryNode[] | null;
}) {
  return (
    <Section id="categories" title="Shop by category">
      {categories === null ? (
        <Unavailable what="Categories" />
      ) : categories.length === 0 ? (
        <p className="text-muted-foreground">No categories yet.</p>
      ) : (
        <CategoryGrid categories={categories} />
      )}
    </Section>
  );
}

export function NewArrivalsSection({
  products,
  topLevel,
}: {
  products: readonly ProductSummary[] | null;
  topLevel?: Readonly<Record<string, CategoryRef>>;
}) {
  return (
    <Section id="new-arrivals" title="New arrivals">
      {products === null ? (
        <Unavailable what="New arrivals" />
      ) : products.length === 0 ? (
        <p className="text-muted-foreground">No products yet.</p>
      ) : (
        <ProductGrid
          products={products}
          label="New arrivals"
          topLevel={topLevel}
          wide
        />
      )}
    </Section>
  );
}
