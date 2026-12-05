import type { APIRequestContext } from "@playwright/test";

type Facet = { value: string; label: string; count: number };
type Item = {
  slug: string;
  name: string;
  brand: { slug: string; name: string };
  price_cents: number;
  availability: string;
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
  /** A product to open. */
  product: Item;
};

async function listing(api: APIRequestContext, query: string): Promise<Listing> {
  const response = await api.get(`/api/v1/products?${query}`);
  if (!response.ok()) throw new Error(`catalog API returned ${response.status()}`);
  return (await response.json()) as Listing;
}

const PAGE_SIZE = 12;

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
  const first = inTop.items[0];
  if (!first || inTop.items.length < 3) throw new Error("not enough products");

  const bulk = await findBulkTerm(api, all.items.map((i) => i.name));
  const term = first.brand.name.split(" ")[0] ?? first.brand.name;
  const found = await listing(api, `q=${encodeURIComponent(term)}&page_size=60`);
  return {
    category: { slug: top.value, name: top.label, total: inTop.pagination.total_items },
    brand: { slug: brand.value, name: brand.label, inCategory: brand.count },
    search: { term, total: found.pagination.total_items },
    bulk,
    compare: inTop.items.slice(0, 3),
    product: first,
  };
}
