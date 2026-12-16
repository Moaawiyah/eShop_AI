import type { APIRequestContext } from "@playwright/test";

type Facet = { value: string; label: string; count: number };
export type Item = {
  product_id: number;
  slug: string;
  name: string;
  brand: { slug: string; name: string };
  price_cents: number;
  availability: string;
  rating: { count: number };
};
type Listing = {
  items: Item[];
  pagination: { total_items: number; total_pages: number };
  facets: { categories: Facet[]; brands: Facet[] };
};

/** Facts about the seeded demo catalog, discovered through the API (never hardcoded). */
export type CatalogFacts = {
  /** A top-level category with at least four products. */
  category: { slug: string; name: string; total: number };
  /** A brand present in that category but not on all of its products. */
  brand: { slug: string; name: string; inCategory: number };
  /** A keyword with some, but not all, results. */
  search: { term: string; total: number };
  /** A keyword with more results than one page (12), for pagination and sorting. */
  bulk: { term: string; total: number };
  /** Three products of the category (comparable). */
  compare: Item[];
  /** An in-stock product to open. */
  product: Item;
  /**
   * Cheapest in-stock products, rotated at random on every read (cheap items are the heavily stocked
   * ones). Commerce specs buy only these, a few units per test, so repeated runs do
   * not drain them and a run never needs the products the concurrency spec exhausts.
   */
  buyable: Item[];
  /** Products in the low-stock category, for the overselling spec (AC-015). */
  lowStock: Item[];
};

async function listing(api: APIRequestContext, query: string): Promise<Listing> {
  const response = await api.get(`/api/v1/products?${query}`);
  if (!response.ok()) throw new Error(`catalog API returned ${response.status()}`);
  return (await response.json()) as Listing;
}

const PAGE_SIZE = 12;

/** Starts the list at a random position so purchases spread over the products. */
function rotated<T>(items: T[]): T[] {
  const start = Math.floor(Math.random() * items.length);
  return [...items.slice(start), ...items.slice(0, start)];
}

/** First product-name word that matches more than one page of results. */
async function findBulkTerm(api: APIRequestContext, names: string[]) {
  const words = new Set(names.flatMap((n) => n.toLowerCase().split(/\s+/)));
  for (const word of words) {
    if (word.length < 3) continue;
    const response = await api.get(`/api/v1/products?q=${encodeURIComponent(word)}`);
    if (!response.ok()) continue;
    const total = ((await response.json()) as Listing).pagination.total_items;
    if (total > PAGE_SIZE) return { term: word, total };
  }
  throw new Error("demo catalog has no keyword with more than one page of results");
}

export async function discoverCatalog(api: APIRequestContext): Promise<CatalogFacts> {
  const all = await listing(api, "page_size=60");
  const top = all.facets.categories.find((c) => c.count >= 4);
  if (!top) throw new Error("demo catalog has no category with four products");
  const inTop = await listing(api, `category=${top.value}&page_size=60`);
  const brand = inTop.facets.brands.find((b) => b.count < inTop.pagination.total_items);
  if (!brand) throw new Error("demo catalog has no brand subset in the category");
  // Prefer an in-stock product with reviews: the product spec checks the labelled demo reviews.
  const inStock = inTop.items.filter((i) => i.availability === "in_stock");
  const first = inStock.find((i) => i.rating.count > 0) ?? inStock[0] ?? inTop.items[0];
  if (!first || inTop.items.length < 3) throw new Error("not enough products");

  const bulk = await findBulkTerm(api, all.items.map((i) => i.name));
  const term = first.brand.name.split(" ")[0] ?? first.brand.name;
  const found = await listing(api, `q=${encodeURIComponent(term)}&page_size=60`);
  const cheapest = all.items
    .filter((i) => i.availability === "in_stock")
    .sort((a, b) => a.price_cents - b.price_cents)
    .slice(0, 8);
  return {
    category: { slug: top.value, name: top.label, total: inTop.pagination.total_items },
    brand: { slug: brand.value, name: brand.label, inCategory: brand.count },
    search: { term, total: found.pagination.total_items },
    bulk,
    compare: inTop.items.slice(0, 3),
    product: first,
    get buyable(): Item[] {
      return rotated(cheapest); // a new rotation per read: tests spread over the products
    },
    lowStock: all.items.filter((i) => i.availability === "low_stock"),
  };
}
