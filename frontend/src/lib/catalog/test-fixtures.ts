/** Typed fixtures for catalog tests (shapes come from the generated schema). */
import type {
  Facets,
  Pagination,
  ProductDetail,
  ProductList,
  ProductSummary,
} from "@/lib/api/models";

export function product(
  overrides: Partial<ProductSummary> = {},
): ProductSummary {
  return {
    product_id: 1,
    slug: "vexel-strider-15-gaming-laptop",
    name: "Vexel Strider 15 Gaming Laptop",
    brand: { slug: "vexel", name: "Vexel" },
    category: { slug: "gaming-laptops", name: "Gaming Laptops" },
    price_cents: 149999,
    list_price_cents: 164999,
    availability: "in_stock",
    rating: { average: 4, count: 3 },
    image: {
      url: "/demo/placeholders/laptops-computers.svg",
      alt_text: "Vexel Strider 15 Gaming Laptop",
      license: "CC0-1.0",
      attribution: "eShop_AI synthetic placeholder image",
    },
    ...overrides,
  };
}

export function facets(overrides: Partial<Facets> = {}): Facets {
  return {
    categories: [
      { value: "laptops", label: "Laptops", count: 5 },
      { value: "desktop-computers", label: "Desktop Computers", count: 2 },
    ],
    brands: [
      { value: "lumora", label: "Lumora", count: 1 },
      { value: "vexel", label: "Vexel", count: 3 },
    ],
    availability: [
      { value: "in_stock", label: "In stock", count: 6 },
      { value: "low_stock", label: "Low stock", count: 0 },
      { value: "out_of_stock", label: "Out of stock", count: 1 },
    ],
    rating: [
      { value: "4", label: "4 stars & up", count: 5 },
      { value: "3", label: "3 stars & up", count: 7 },
    ],
    price: { min_cents: 69999, max_cents: 219999 },
    attributes: [
      {
        key: "cpu",
        name: "Processor",
        data_type: "text",
        unit: null,
        values: [
          { value: "Lumora L5", label: "Lumora L5", count: 1 },
          { value: "Vexel V9", label: "Vexel V9", count: 2 },
        ],
      },
      {
        key: "ram_gb",
        name: "Memory",
        data_type: "numeric",
        unit: "GB",
        values: [{ value: "16", label: "16 GB", count: 3 }],
      },
    ],
    ...overrides,
  };
}

export function pagination(overrides: Partial<Pagination> = {}): Pagination {
  return {
    page: 1,
    page_size: 12,
    total_items: 1,
    total_pages: 1,
    total_items_capped: false,
    ...overrides,
  };
}

export function productList(overrides: Partial<ProductList> = {}): ProductList {
  return {
    items: [product()],
    pagination: pagination(),
    facets: facets(),
    ...overrides,
  };
}

export function detail(overrides: Partial<ProductDetail> = {}): ProductDetail {
  const base = product();
  const image = base.image ?? {
    url: "/demo/placeholders/laptops-computers.svg",
    alt_text: base.name,
    license: "CC0-1.0",
    attribution: "eShop_AI synthetic placeholder image",
  };
  return {
    ...base,
    sku: "LC-GL-0001",
    description: "A 15.6 inch gaming laptop.",
    category_path: [
      { slug: "laptops-computers", name: "Laptops & Computers" },
      { slug: "laptops", name: "Laptops" },
      { slug: "gaming-laptops", name: "Gaming Laptops" },
    ],
    specifications: [
      {
        key: "ram_gb",
        name: "Memory",
        value: 16,
        unit: "GB",
        display: "16 GB",
      },
      {
        key: "cpu",
        name: "Processor",
        value: "Vexel V9",
        unit: null,
        display: "Vexel V9",
      },
    ],
    images: [
      image,
      { ...image, url: "/demo/placeholders/audio.svg", alt_text: "Side view" },
    ],
    reviews: [
      {
        author_display_name: "Demo shopper Rosa",
        rating: 3,
        title: "Heavy to carry",
        body: "Bulkier than expected.",
        created_at: "2025-09-17T12:00:00Z",
        is_demo: true,
      },
    ],
    ...overrides,
  };
}
