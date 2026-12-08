import type {
  Address,
  Cart,
  CartLine,
  OrderDetail,
  Order,
} from "@/lib/api/models";

/** Typed builders for the commerce component tests. */

export function cartLine(overrides: Partial<CartLine> = {}): CartLine {
  return {
    product: {
      product_id: 7,
      slug: "vexel-strider",
      name: "Vexel Strider 15",
      brand_name: "Vexel",
      image: null,
      availability: "in_stock",
      unit_price_cents: 149_999,
    },
    quantity: 2,
    line_total_cents: 299_998,
    notices: [],
    ...overrides,
  };
}

export function cart(overrides: Partial<Cart> = {}): Cart {
  return {
    lines: [cartLine()],
    item_count: 2,
    subtotal_cents: 299_998,
    shipping_options: [
      { method: "standard", price_cents: 0, total_cents: 299_998 },
      { method: "express", price_cents: 1_500, total_cents: 301_498 },
    ],
    ...overrides,
  };
}

export function address(overrides: Partial<Address> = {}): Address {
  return {
    id: 3,
    full_name: "Ada Lovelace",
    line1: "1 Analytical Way",
    line2: null,
    city: "London",
    region: null,
    postal_code: "N1 9GU",
    country_code: "GB",
    is_default: true,
    created_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export function order(overrides: Partial<Order> = {}): Order {
  return {
    order_number: "ORD-20261201-ABC123",
    status: "paid",
    created_at: "2026-12-01T10:00:00Z",
    items: [
      {
        sku: "LC-GL-0001",
        product_name: "Vexel Strider 15",
        unit_price_cents: 149_999,
        quantity: 2,
        line_total_cents: 299_998,
      },
    ],
    subtotal_cents: 299_998,
    shipping_cents: 0,
    total_cents: 299_998,
    shipping_method: "standard",
    shipping_address: {
      full_name: "Ada Lovelace",
      line1: "1 Analytical Way",
      city: "London",
      postal_code: "N1 9GU",
      country_code: "GB",
    },
    tracking_number: "SIM-TRACK-1",
    payment_outcome: "approved",
    ...overrides,
  };
}

export function orderDetail(overrides: Partial<OrderDetail> = {}): OrderDetail {
  return {
    ...order(),
    cancellable: true,
    timeline: [
      {
        code: "paid",
        label: "Payment approved",
        at: "2026-12-01T10:00:00Z",
        occurred: true,
        simulated: false,
        note: null,
      },
      {
        code: "shipped",
        label: "Shipped",
        at: "2026-12-02T10:00:00Z",
        occurred: false,
        simulated: true,
        note: null,
      },
    ],
    ...overrides,
  };
}
