import { Card } from "@astryxdesign/core/Card";
import { Text } from "@astryxdesign/core/Text";
import Link from "next/link";

import { CompareToggle } from "@/components/compare/compare-toggle";
import { PointerTilt } from "@/components/motion/pointer-tilt";
import { Badge } from "@/components/ui/badge";
import type { CategoryRef, ProductSummary } from "@/lib/api/models";
import { categoryTint } from "@/lib/catalog/category-tint";

import { AvailabilityBadge } from "./availability-badge";
import { discountPercent, Price } from "./price";
import { ProductImage } from "./product-image";
import { RatingSummary } from "./rating-summary";
import { SimulatedNote } from "./simulated-note";

const IMAGE_SIZES = "(min-width: 1024px) 25vw, (min-width: 640px) 33vw, 50vw";

type ProductCardProps = {
  product: ProductSummary;
  /** Top-level category: colours the image; the compare toggle is shown only when known. */
  topCategory?: CategoryRef;
  /** Load the image eagerly and at high priority (cards above the fold: the LCP candidate). */
  priorityImage?: boolean;
};

/** An image in its department's colour with the details below; the name link covers the card. */
export function ProductCard({
  product,
  topCategory,
  priorityImage,
}: ProductCardProps) {
  const discount = discountPercent(
    product.price_cents,
    product.list_price_cents,
  );
  return (
    <PointerTilt
      as="article"
      className="group relative flex w-full flex-col rounded-2xl has-[a:focus-visible]:ring-3 has-[a:focus-visible]:ring-ring"
    >
      <Card
        variant={categoryTint(topCategory?.slug)}
        padding={0}
        className="depth-surface relative aspect-square overflow-hidden"
      >
        <ProductImage
          image={product.image}
          sizes={IMAGE_SIZES}
          priority={priorityImage}
          className="depth-raised group-hover:scale-105"
        />
        {discount ? (
          <Badge className="absolute top-3 left-3">Save {discount}%</Badge>
        ) : null}
      </Card>
      <div className="flex flex-1 flex-col gap-1.5 px-1 pt-3 pb-2">
        <Text type="supporting" color="secondary">
          {product.brand.name}
        </Text>
        <Text as="h3" display="block" weight="medium" textWrap="pretty">
          <Link
            href={`/p/${encodeURIComponent(product.slug)}`}
            className="outline-none group-hover:underline after:absolute after:inset-0 after:content-['']"
          >
            {product.name}
          </Link>
        </Text>
        <RatingSummary rating={product.rating} />
        <div className="mt-auto space-y-2 pt-1">
          <Price
            priceCents={product.price_cents}
            listPriceCents={product.list_price_cents}
          />
          <SimulatedNote />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <AvailabilityBadge availability={product.availability} />
            {topCategory ? (
              <CompareToggle
                item={{
                  slug: product.slug,
                  name: product.name,
                  topSlug: topCategory.slug,
                  topName: topCategory.name,
                }}
              />
            ) : null}
          </div>
        </div>
      </div>
    </PointerTilt>
  );
}
