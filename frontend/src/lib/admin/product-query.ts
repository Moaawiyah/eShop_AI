export const PRODUCT_STATUSES = ["draft", "active", "archived"] as const;
export type ProductStatus = (typeof PRODUCT_STATUSES)[number];

/** Product list filters as kept in the page URL. */
export type ProductQuery = {
  q?: string;
  status?: ProductStatus;
  categoryId?: number;
  brand?: string;
  page: number;
};

type RawParams = Record<string, string | string[] | undefined>;

const MAX_TEXT = 100;
export const PRODUCT_PAGE_SIZE = 20;

function first(raw: string | string[] | undefined): string | undefined {
  const value = typeof raw === "string" ? raw : raw?.[0];
  const trimmed = value?.trim().slice(0, MAX_TEXT);
  return trimmed ? trimmed : undefined;
}

function positiveInt(value: string | undefined): number | undefined {
  if (value === undefined || !/^\d{1,9}$/.test(value)) return undefined;
  const number = Number(value);
  return number >= 1 ? number : undefined;
}

function toStatus(value: string | undefined): ProductStatus | undefined {
  return PRODUCT_STATUSES.find((status) => status === value);
}

/** Untrusted URL parameters in, a safe query out (invalid values are dropped). */
export function parseProductQuery(params: RawParams): ProductQuery {
  return {
    q: first(params.q),
    status: toStatus(first(params.status)),
    categoryId: positiveInt(first(params.category_id)),
    brand: first(params.brand),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

/** Query string (no leading `?`); empty filters are omitted. */
export function serializeProductQuery(query: ProductQuery): string {
  const search = new URLSearchParams();
  const entries: [string, string | number | undefined][] = [
    ["q", query.q],
    ["status", query.status],
    ["category_id", query.categoryId],
    ["brand", query.brand],
    ["page", query.page > 1 ? query.page : undefined],
  ];
  for (const [key, value] of entries) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  return search.toString();
}

export function productListHref(query: ProductQuery): string {
  const search = serializeProductQuery(query);
  return search ? `/admin/products?${search}` : "/admin/products";
}

/** The API's query parameters. */
export function toProductApiQuery(query: ProductQuery) {
  return {
    q: query.q,
    status: query.status,
    category_id: query.categoryId,
    brand: query.brand,
    page: query.page,
    page_size: PRODUCT_PAGE_SIZE,
  };
}
