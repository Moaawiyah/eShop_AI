import type { ProductSummary } from "@/lib/api/models";

import type { AssistantProduct } from "./models";

/**
 * The assistant's product as the storefront card's model. Every value comes
 * from the structured `products` field (live catalog data), never from the
 * message text.
 */
export function toProductSummary(product: AssistantProduct): ProductSummary {
  return {
    product_id: product.product_id,
    slug: product.slug,
    name: product.name,
    brand: { slug: product.brand, name: product.brand },
    category: { slug: product.category_slug, name: product.category_slug },
    price_cents: product.price_cents,
    list_price_cents: product.list_price_cents,
    availability: product.availability,
    rating: { average: product.rating_average, count: product.rating_count },
    image: product.image_url
      ? {
          url: product.image_url,
          alt_text: product.name,
          license: "",
          attribution: "",
        }
      : null,
  };
}
