import { Heading } from "@astryxdesign/core/Heading";
import type { ReactNode } from "react";

import { ProductGrid } from "@/components/catalog/product-grid";
import type {
  CategoryNode,
  CategoryRef,
  ProductSummary,
} from "@/lib/api/models";

import { CategoryGrid } from "./category-grid";
import { ProductShelf } from "./product-shelf";

type SectionProps = { id: string; children: ReactNode };

function SectionHeading({ id, children }: SectionProps) {
  return (
    <Heading level={2} id={`${id}-heading`} className="tracking-tight">
      {children}
    </Heading>
  );
}

function Section({ id, children }: SectionProps) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-heading`}
      className="mx-auto max-w-6xl scroll-mt-20 px-4 py-8 sm:px-6"
    >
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
    <Section id="categories">
      <div className="mb-6">
        <SectionHeading id="categories">Shop by category</SectionHeading>
      </div>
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

export type ProductView = {
  value: string;
  label: string;
  products: readonly ProductSummary[] | null;
};

export function ProductsSection({
  views,
  topLevel,
}: {
  views: readonly ProductView[];
  topLevel?: Readonly<Record<string, CategoryRef>>;
}) {
  return (
    <Section id="products">
      <ProductShelf
        title={<SectionHeading id="products">Products</SectionHeading>}
        views={views.map(({ value, label, products }) => ({
          value,
          label,
          content:
            products === null ? (
              <Unavailable what="Products" />
            ) : products.length === 0 ? (
              <p className="text-muted-foreground">No products yet.</p>
            ) : (
              <ProductGrid
                products={products}
                label={label}
                topLevel={topLevel}
                wide
              />
            ),
        }))}
      />
    </Section>
  );
}
