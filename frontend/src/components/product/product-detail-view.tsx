import type { ReactNode } from "react";

import { AddToCart } from "@/components/cart/add-to-cart";
import { AvailabilityBadge } from "@/components/catalog/availability-badge";
import { Breadcrumbs } from "@/components/catalog/breadcrumbs";
import { discountPercent, Price } from "@/components/catalog/price";
import { SyntheticOnly } from "@/components/catalog/profile-context";
import { RatingSummary } from "@/components/catalog/rating-summary";
import { SimulatedNote } from "@/components/catalog/simulated-note";
import { CompareToggle } from "@/components/compare/compare-toggle";
import { Badge } from "@/components/ui/badge";
import type { ProductDetail } from "@/lib/api/models";
import { categoryTint } from "@/lib/catalog/category-tint";
import { toCompareItem } from "@/lib/compare/rules";

import { Attribution } from "./attribution";
import { ImageGallery } from "./image-gallery";
import { ReviewsSection } from "./reviews-section";
import { SpecTable } from "./spec-table";

/** Product detail page body (server component). */
export function ProductDetailView({
  product,
  wishlist,
}: {
  product: ProductDetail;
  /** Session-aware wishlist control (streamed; the page itself stays public). */
  wishlist?: ReactNode;
}) {
  const images = product.images.length > 0 ? product.images : [];
  const discount = discountPercent(
    product.price_cents,
    product.list_price_cents,
  );
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 pb-28 sm:px-6">
      <Breadcrumbs path={product.category_path} current={product.name} />
      <div className="mt-6 grid gap-8 lg:grid-cols-2 lg:gap-12">
        <ImageGallery
          images={images}
          tint={categoryTint(product.category_path[0]?.slug)}
        />
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">{product.brand.name}</p>
          <h1 className="text-title font-semibold text-balance">
            {product.name}
          </h1>
          <p className="text-sm text-muted-foreground">
            SKU: <span className="font-mono">{product.sku}</span>
          </p>
          <RatingSummary rating={product.rating} />
          <div className="flex flex-wrap items-center gap-3">
            <Price
              priceCents={product.price_cents}
              listPriceCents={product.list_price_cents}
              className="[&>span:nth-child(2)]:text-3xl"
            />
            {discount ? <Badge>Save {discount}%</Badge> : null}
          </div>
          <AvailabilityBadge availability={product.availability} />
          <SimulatedNote />
          <p className="max-w-prose text-pretty">{product.description}</p>
          <AddToCart
            productId={product.product_id}
            name={product.name}
            availability={product.availability}
          />
          <div className="flex flex-wrap items-start gap-3">
            {wishlist}
            <CompareToggle item={toCompareItem(product)} />
          </div>
        </div>
      </div>
      <section aria-labelledby="specs-heading" className="mt-12">
        <h2 id="specs-heading" className="mb-4 text-xl font-semibold">
          Specifications
        </h2>
        <SpecTable
          specifications={product.specifications}
          identifiers={
            product.data_source
              ? { mpn: product.mpn, gtin: product.gtin }
              : undefined
          }
        />
      </section>
      <SyntheticOnly>
        <section aria-labelledby="reviews-heading" className="mt-12">
          <h2 id="reviews-heading" className="mb-1 text-xl font-semibold">
            Customer reviews
          </h2>
          <p className="mb-4 text-sm text-muted-foreground">
            These reviews are synthetic demo content, not from real customers.
          </p>
          <ReviewsSection reviews={product.reviews} />
        </section>
      </SyntheticOnly>
      <div className="mt-12 border-t pt-6">
        <Attribution
          images={product.images}
          dataSource={product.data_source}
          brandName={product.brand.name}
        />
      </div>
    </div>
  );
}
