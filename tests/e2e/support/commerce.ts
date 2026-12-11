import { randomBytes } from "node:crypto";

import { expect, type APIRequestContext, type PlaywrightWorkerArgs } from "@playwright/test";

import { ANONYMOUS, csrfToken, originOf, registerViaApi, signInViaApi } from "./api";
import { newCustomer, type Customer } from "./env";

/** A shipping address that passes the API validation (synthetic). */
export const ADDRESS = {
  full_name: "Ada Tester",
  line1: "1 Example Street",
  line2: null,
  city: "Springfield",
  region: "IL",
  postal_code: "62701",
  country_code: "US",
};

export type Outcome = "approved" | "declined" | "processing_error";
type Who = { request: APIRequestContext; baseURL: string };

/** A state-changing API call with CSRF token and Origin, through the frontend proxy. */
export async function send(
  who: Who,
  method: "PUT" | "POST" | "PATCH" | "DELETE",
  path: string,
  data?: unknown,
  headers: Record<string, string> = {},
) {
  const token = await csrfToken(who.request);
  return who.request.fetch(path, {
    method,
    data,
    headers: { "x-csrf-token": token, origin: originOf(who.baseURL), ...headers },
  });
}

/** A fresh registered and signed-in API client (own cookie jar). */
export type ApiShopper = Who & { customer: Customer };

export async function apiShopper(
  playwright: PlaywrightWorkerArgs["playwright"],
  baseURL: string,
): Promise<ApiShopper> {
  const request = await playwright.request.newContext({ baseURL, storageState: ANONYMOUS });
  const customer = newCustomer();
  await registerViaApi(request, baseURL, customer);
  await signInViaApi(request, baseURL, customer);
  return { customer, request, baseURL };
}

/**
 * `count` signed-in clients. Registration runs in parallel; sign-in runs one at a time,
 * because the backend charges the per-address limit (5 a minute) up front and refunds it
 * after a success, so concurrent sign-ins from one address are rejected with 429.
 */
export async function apiShoppers(
  playwright: PlaywrightWorkerArgs["playwright"],
  baseURL: string,
  count: number,
): Promise<ApiShopper[]> {
  const shoppers = await Promise.all(
    Array.from({ length: count }, async () => {
      const request = await playwright.request.newContext({ baseURL, storageState: ANONYMOUS });
      const customer = newCustomer();
      await registerViaApi(request, baseURL, customer);
      return { customer, request, baseURL };
    }),
  );
  for (const s of shoppers) await signInViaApi(s.request, baseURL, s.customer);
  return shoppers;
}

export const idempotencyKey = (): string => `e2e-${randomBytes(12).toString("hex")}`;

export type CartJson = {
  lines: { product: { product_id: number; unit_price_cents: number }; quantity: number }[];
  item_count: number;
  subtotal_cents: number;
  shipping_options: { method: string; price_cents: number; total_cents: number }[];
};

export async function getCart(request: APIRequestContext): Promise<CartJson> {
  const response = await request.get("/api/v1/cart");
  expect(response.status()).toBe(200);
  return (await response.json()) as CartJson;
}

export async function addToCart(who: Who, productId: number, quantity: number): Promise<CartJson> {
  const response = await send(who, "PUT", `/api/v1/cart/items/${productId}`, { quantity });
  expect(response.status(), "add to cart").toBe(200);
  return (await response.json()) as CartJson;
}

export function orderBody(
  total: number,
  outcome: Outcome = "approved",
  method: "standard" | "express" = "standard",
) {
  return {
    shipping_address: ADDRESS,
    shipping_method: method,
    payment_outcome: outcome,
    expected_total_cents: total,
  };
}

/** Places an order for the cart's current contents (standard shipping); returns the raw response. */
export async function placeOrder(
  who: Who,
  outcome: Outcome = "approved",
  key: string = idempotencyKey(),
) {
  const cart = await getCart(who.request);
  const standard = cart.shipping_options.find((o) => o.method === "standard");
  return send(who, "POST", "/api/v1/orders", orderBody(standard?.total_cents ?? 0, outcome), {
    "idempotency-key": key,
  });
}

/** Adds the product and places an approved order; returns the order number. */
export async function orderViaApi(who: Who, productId: number, quantity = 1): Promise<string> {
  await addToCart(who, productId, quantity);
  const response = await placeOrder(who);
  expect(response.status(), "place order").toBe(201);
  const order = (await response.json()) as { order_number: string; status: string };
  expect(order.status).toBe("paid");
  return order.order_number;
}

/** "$1,234.50" for integer cents (the storefront format). */
export const usd = (cents: number): string =>
  `$${(cents / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
