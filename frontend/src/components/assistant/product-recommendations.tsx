import { ScaleIcon } from "lucide-react";
import Link from "next/link";

import { ProductCard } from "@/components/catalog/product-card";
import { SimulatedNote } from "@/components/catalog/simulated-note";
import { Button } from "@/components/ui/button";
import { SIMULATED_RECOMMENDATIONS } from "@/lib/catalog/profile-text";
import type { AssistantProduct } from "@/lib/assistant/models";
import { toProductSummary } from "@/lib/assistant/product";
import { MAX_COMPARE } from "@/lib/compare/rules";
import { compareHref } from "@/lib/compare/url";

type ProductRecommendationsProps = {
  products: readonly AssistantProduct[];
  /** Slugs the backend chose to compare; defaults to the first products. */
  compareSlugs?: readonly string[];
};

/**
 * Cards come only from the structured `products` field (live catalog data),
 * rendered with the storefront card; prices are never read from message text.
 */
export function ProductRecommendations({
  products,
  compareSlugs,
}: ProductRecommendationsProps) {
  if (products.length === 0) return null;
  const slugs = (compareSlugs ?? products.map((p) => p.slug)).slice(
    0,
    MAX_COMPARE,
  );
  return (
    <div className="flex flex-col gap-3">
      <SimulatedNote text={SIMULATED_RECOMMENDATIONS} className="px-1" />
      <ul
        aria-label="Recommended products"
        className="grid grid-cols-2 gap-3 lg:grid-cols-3"
      >
        {products.map((product) => (
          <li key={product.slug} className="flex flex-col gap-2">
            <ProductCard product={toProductSummary(product)} />
            {product.reason ? (
              <p className="px-1 text-sm text-muted-foreground">
                {product.reason}
              </p>
            ) : null}
          </li>
        ))}
      </ul>
      {slugs.length >= 2 ? (
        <Button asChild variant="outline" size="lg" className="self-start">
          <Link href={compareHref(slugs)}>
            <ScaleIcon aria-hidden="true" />
            Compare these
          </Link>
        </Button>
      ) : null}
    </div>
  );
}
