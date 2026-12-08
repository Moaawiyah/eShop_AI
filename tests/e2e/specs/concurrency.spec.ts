// AC-015, NFR-REL-001: concurrent checkouts never oversell. Browser-independent (API only).
// Backend integration tests cover the exact stock arithmetic with controlled stock
// (backend/tests/integration/test_checkout_concurrency.py). This spec exercises the whole
// deployed stack (proxy, sessions, CSRF, database) against a seeded low-stock product.
// It drains that product, so it takes the last low-stock products of the listing (one per
// repeat) and no other spec buys them. Re-run `python -m app.seed demo` to restore stock.
import { apiShopper, apiShoppers, idempotencyKey, orderBody, send } from "../support/commerce";
import { expect, test } from "../support/fixtures";

const CUSTOMERS = 12;

type Listing = { items: { product_id: number; slug: string; availability: string }[] };
type Problem = { code: string };

test("concurrent checkouts of a low-stock product never oversell", async ({
  playwright,
  baseURL,
  request,
}, testInfo) => {
  test.setTimeout(90_000);
  const origin = baseURL ?? "";
  const listing = (await (await request.get("/api/v1/products?page_size=60")).json()) as Listing;
  const lowStock = listing.items.filter((i) => i.availability === "low_stock").reverse();
  const target = lowStock[testInfo.repeatEachIndex];
  test.skip(
    !target,
    "no low-stock product left (earlier runs drained them); re-run `python -m app.seed demo`",
  );
  if (!target) return;

  const shoppers = await apiShoppers(playwright, origin, CUSTOMERS);
  // Everyone puts one unit in the cart (a late shopper may already see the product sold out).
  const carts = await Promise.all(
    shoppers.map((s) => send(s, "PUT", `/api/v1/cart/items/${target.product_id}`, { quantity: 1 })),
  );
  const inCart = shoppers.filter((_, i) => carts[i]?.status() === 200);
  expect(inCart.length, "shoppers who could add a unit").toBeGreaterThan(0);
  for (const response of carts.filter((r) => r.status() !== 200)) {
    expect(response.status()).toBe(409);
  }

  // The same instant: every cart is checked out.
  const responses = await Promise.all(
    inCart.map(async (s) => {
      const cart = (await (await s.request.get("/api/v1/cart")).json()) as {
        shipping_options: { method: string; total_cents: number }[];
      };
      const total = cart.shipping_options.find((o) => o.method === "standard")?.total_cents ?? 0;
      return send(s, "POST", "/api/v1/orders", orderBody(total), { "idempotency-key": idempotencyKey() });
    }),
  );

  let paid = 0;
  for (const response of responses) {
    expect(response.status(), "never a server error").toBeLessThan(500);
    if (response.status() === 201) {
      expect(((await response.json()) as { status: string }).status).toBe("paid");
      paid += 1;
    } else {
      expect(response.status()).toBe(409);
      expect(["out_of_stock", "insufficient_stock"]).toContain(((await response.json()) as Problem).code);
    }
  }
  testInfo.annotations.push({
    type: "outcome",
    description: `${target.slug}: ${paid} paid, ${inCart.length - paid} refused of ${inCart.length}`,
  });
  expect(paid, "at least one shopper got a unit").toBeGreaterThan(0);
  expect(paid, "no more paid orders than the low-stock threshold allows").toBeLessThanOrEqual(5);
  expect(paid, "demand exceeded stock, so some checkouts failed").toBeLessThan(inCart.length);

  // The product is sold out and further purchases are refused.
  const after = (await (await request.get(`/api/v1/products/${target.slug}`)).json()) as {
    availability: string;
  };
  expect(after.availability).toBe("out_of_stock");
  const latecomer = await apiShopper(playwright, origin);
  const late = await send(latecomer, "PUT", `/api/v1/cart/items/${target.product_id}`, { quantity: 1 });
  expect(late.status()).toBe(409);

  for (const s of [...shoppers, latecomer]) await s.request.dispose();
});
