import Link from "next/link";

import { CompareToggle } from "@/components/compare/compare-toggle";
import type { CategoryRef, ProductSummary } from "@/lib/api/models";

import { AvailabilityBadge } from "./availability-badge";
import { Price } from "./price";
import { ProductImage } from "./product-image";
import { RatingSummary } from "./rating-summary";

const IMAGE_SIZES = "(min-width: 1024px) 25vw, (min-width: 640px) 33vw, 50vw";

/** A crisp product tile; the whole card is one link via the stretched name link. */
type ProductCardProps = {
  product: ProductSummary;
  /** Top-level category; the compare toggle is shown only when known. */
  topCategory?: CategoryRef;
  /** Load the image eagerly and at high priority (cards above the fold: the LCP candidate). */
  priorityImage?: boolean;
};

export function ProductCard({
  product,
  topCategory,
  priorityImage,
}: ProductCardProps) {
  return (
    <article className="group relative flex w-full flex-col overflow-hidden rounded-2xl border bg-card text-card-foreground transition-shadow focus-within:ring-3 focus-within:ring-ring/50 hover:shadow-md">
      <div className="relative aspect-square bg-muted">
        <ProductImage
          image={product.image}
          sizes={IMAGE_SIZES}
          priority={priorityImage}
        />
      </div>
      <div className="flex flex-1 flex-col gap-2 p-4">
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          {product.brand.name}
        </p>
        <h3 className="text-base leading-snug font-medium">
          <Link
            href={`/p/${encodeURIComponent(product.slug)}`}
            className="outline-none after:absolute after:inset-0 after:content-[''] hover:underline"
          >
            {product.name}
          </Link>
        </h3>
        <RatingSummary rating={product.rating} />
        <div className="mt-auto flex flex-col gap-2 pt-2">
          <Price
            priceCents={product.price_cents}
            listPriceCents={product.list_price_cents}
          />
          <AvailabilityBadge availability={product.availability} />
          {topCategory ? (
            <CompareToggle
              item={{
                slug: product.slug,
                name: product.name,
                topSlug: topCategory.slug,
                topName: topCategory.name,
              }}
              className="self-start"
            />
          ) : null}
        </div>
      </div>
    </article>
  );
}
