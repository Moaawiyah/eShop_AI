// AC-015, NFR-REL-001: concurrent checkouts never oversell. Browser-independent (API only).
// Backend integration tests cover the exact stock arithmetic with controlled stock
// (backend/tests/integration/test_checkout_concurrency.py). This spec exercises the whole
// deployed stack (proxy, sessions, CSRF, database) against a low-stock product it creates itself
// (SHOP-078): an administrator makes a category and an active product and receives exactly the
// low-stock threshold, so the test never depends on seeded stock and never skips. The product and the
// category are archived afterwards; the demo catalog is untouched.
import {
  adjustStock,
  createCategory,
  createProduct,
  retire,
  type OwnCategory,
  type OwnProduct,
} from "../support/admin-data";
import { apiShopper, apiShoppers, idempotencyKey, orderBody, send } from "../support/commerce";
import { expect, test } from "../support/admin-fixtures";

const CUSTOMERS = 12;

type Problem = { code: string };

test("concurrent checkouts of a low-stock product never oversell", async ({
  playwright,
  baseURL,
  request,
  api,
}, testInfo) => {
  test.setTimeout(90_000);
  const origin = baseURL ?? "";
  const category: OwnCategory = await createCategory(api);
  let product: OwnProduct | null = null;
  try {
    product = await createProduct(api, category.id, { activate: true });
    const listed = await api.request.get(`/api/v1/admin/inventory?q=${product.sku}`);
    expect(listed.status(), await listed.text()).toBe(200);
    const threshold =
      ((await listed.json()) as { items: { low_stock_threshold: number }[] }).items[0]
        ?.low_stock_threshold ?? 5;
    expect(threshold).toBeGreaterThan(0);
    await adjustStock(api, product.id, threshold);
    const seen = (await (await request.get(`/api/v1/products/${product.slug}`)).json()) as {
      availability: string;
    };
    expect(seen.availability, "the product starts as low stock").toBe("low_stock");
    await race(playwright, origin, request, testInfo, { product_id: product.id, slug: product.slug });
  } finally {
    await retire(api, product, category);
  }
});

type Target = { product_id: number; slug: string };

async function race(
  playwright: import("@playwright/test").PlaywrightWorkerArgs["playwright"],
  origin: string,
  request: import("@playwright/test").APIRequestContext,
  testInfo: import("@playwright/test").TestInfo,
  target: Target,
): Promise<void> {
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
}
