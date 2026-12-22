/** Fixed texts of the `realworld` profile (real product data, simulated commerce). */
export const SIMULATED_PRICE_STOCK = "Simulated price and stock";
export const SIMULATED_RECOMMENDATIONS =
  "Prices and stock shown here are simulated.";
export const SIMULATED_ORDER =
  "Prices, stock, payment and delivery of this order are simulated. Nothing is shipped.";
export const SIMULATED_CART =
  "Prices, stock, payments and delivery are simulated.";
export const REALWORLD_NOTICE =
  "Real product information from cited sources. Prices, stock, orders, payments and delivery are simulated. No product is sold here.";
export const NO_AFFILIATION_NOTICE =
  "Brand and product names belong to their owners and are used only to identify the products.";
export const SYNTHETIC_DESCRIPTION =
  "eShop_AI is a portfolio demo of a cloud-native, AI-assisted electronics storefront. All payments are simulated.";
export const REALWORLD_DESCRIPTION = `eShop_AI is a portfolio demo of a cloud-native, AI-assisted electronics storefront. ${REALWORLD_NOTICE}`;

/** The site description (root metadata) of a profile. */
export function siteDescription(profile: "synthetic" | "realworld"): string {
  return profile === "realworld"
    ? REALWORLD_DESCRIPTION
    : SYNTHETIC_DESCRIPTION;
}
