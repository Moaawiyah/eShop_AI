import type {
  AdminAttribute,
  AdminCategory,
  AdminProduct,
} from "@/lib/api/models";

export const attr = (
  key: string,
  over: Partial<AdminAttribute> = {},
): AdminAttribute => ({
  key,
  name: key.toUpperCase(),
  data_type: "text",
  unit: null,
  filterable: false,
  comparable: false,
  required: false,
  ...over,
});

export function category(
  id: number,
  over: Partial<AdminCategory> = {},
): AdminCategory {
  return {
    id,
    parent_id: null,
    slug: `cat-${id}`,
    name: `Category ${id}`,
    depth: 0,
    sort_order: id,
    archived: false,
    updated_at: "2026-12-01T10:00:00Z",
    attributes: [],
    children: [],
    ...over,
  };
}

/**
 * 1 Electronics (brand)
 *   2 Laptops (ram_gb numeric required, touch boolean)
 *     3 Gaming (refresh_hz numeric unit Hz)
 *   4 Audio
 * 5 Archived top
 */
export function sampleTree(): AdminCategory[] {
  const gaming = category(3, {
    parent_id: 2,
    depth: 2,
    name: "Gaming",
    attributes: [attr("refresh_hz", { data_type: "numeric", unit: "Hz" })],
  });
  const laptops = category(2, {
    parent_id: 1,
    depth: 1,
    name: "Laptops",
    attributes: [
      attr("ram_gb", { data_type: "numeric", unit: "GB", required: true }),
      attr("touch", { data_type: "boolean" }),
    ],
    children: [gaming],
  });
  const audio = category(4, { parent_id: 1, depth: 1, name: "Audio" });
  const top = category(1, {
    name: "Electronics",
    attributes: [attr("brand_line")],
    children: [laptops, audio],
  });
  return [top, category(5, { name: "Old", archived: true })];
}

export function product(over: Partial<AdminProduct> = {}): AdminProduct {
  return {
    id: 7,
    sku: "LAP-1",
    slug: "lap-1",
    name: "Laptop <b>One</b>",
    brand: "Acme",
    category_id: 2,
    category_name: "Laptops",
    price_cents: 149999,
    status: "draft",
    updated_at: "2026-12-02T09:00:00Z",
    description: "Nice",
    brand_slug: "acme",
    list_price_cents: null,
    specifications: { ram_gb: 16, touch: true },
    images: [],
    on_hand: 42,
    ...over,
  };
}
