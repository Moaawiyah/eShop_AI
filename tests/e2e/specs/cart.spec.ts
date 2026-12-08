// CW-05, AC-010, AC-011: guest cart, server-side totals, no client-forged prices, merge on sign-in.
import type { Page } from "@playwright/test";

import { signInViaApi } from "../support/api";
import { addToCart, apiShopper, getCart, send, usd } from "../support/commerce";
import { expect, test } from "../support/fixtures";

const cartLink = (page: Page, text: RegExp | string) =>
  page.getByRole("link", { name: text }).first();

async function addFromProductPage(page: Page, slug: string, quantity: number) {
  await page.goto(`/p/${slug}`);
  await page.getByLabel("Quantity", { exact: true }).selectOption(String(quantity));
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByRole("link", { name: "View cart" })).toBeVisible();
}

test("a guest adds a product, sees totals and shipping options, edits and removes", async ({
  page,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  await addFromProductPage(page, item.slug, 2);
  await expect(cartLink(page, "Cart, 2 items")).toBeVisible();

  await page.goto("/cart");
  const row = page.getByRole("listitem").filter({ hasText: item.name });
  await expect(row.getByText(`${usd(item.price_cents)} each`)).toBeVisible();
  await expect(row).toContainText(usd(item.price_cents * 2));
  const summary = page.getByRole("region", { name: "Order summary" });
  await expect(summary).toContainText(`Subtotal (2 items)${usd(item.price_cents * 2)}`);
  const cart = await getCart(page.context().request);
  await expect(summary.getByRole("listitem")).toHaveCount(cart.shipping_options.length);
  for (const option of cart.shipping_options) {
    await expect(summary).toContainText(option.price_cents === 0 ? "Free" : usd(option.price_cents));
  }
  await expect(summary.getByRole("link", { name: "Sign in to check out" })).toBeVisible();

  await page.getByLabel(`Quantity of ${item.name}`).selectOption("3");
  await expect(summary).toContainText(`Subtotal (3 items)${usd(item.price_cents * 3)}`);
  await expect(cartLink(page, "Cart, 3 items")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel(`Quantity of ${item.name}`)).toHaveValue("3");

  await page.getByRole("button", { name: `Remove ${item.name} from cart` }).click();
  await expect(page.getByRole("heading", { name: "Your cart is empty" })).toBeVisible();
  await expect(cartLink(page, "Cart")).toBeVisible();
});

test("a forged price is rejected and totals stay server-side (AC-010)", async ({
  page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const who = { request: page.context().request, baseURL: baseURL ?? "" };
  const before = await addToCart(who, item.product_id, 1);
  const forged = await send(who, "PUT", `/api/v1/cart/items/${item.product_id}`, {
    quantity: 1,
    price_cents: 1,
    unit_price_cents: 1,
  });
  expect(forged.status()).toBe(422);
  const after = await getCart(who.request);
  expect(after.subtotal_cents).toBe(before.subtotal_cents);
  expect(after.subtotal_cents).toBe(item.price_cents);
  await page.goto("/cart");
  await expect(page.getByRole("region", { name: "Order summary" })).toContainText(
    usd(item.price_cents),
  );
});

test("a quantity above the per-item maximum is rejected", async ({ page, baseURL, catalog }) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const who = { request: page.context().request, baseURL: baseURL ?? "" };
  const response = await send(who, "PUT", `/api/v1/cart/items/${item.product_id}`, { quantity: 11 });
  expect(response.status()).toBeGreaterThanOrEqual(400);
  expect(response.status()).toBeLessThan(500);
  expect((await getCart(who.request)).item_count).toBe(0);
});

test("a guest cart merges into the customer cart on sign-in (AC-011)", async ({
  page,
  playwright,
  baseURL,
  catalog,
}) => {
  const [a, b] = catalog.buyable;
  if (!a || !b) throw new Error("need two buyable products");
  const origin = baseURL ?? "";
  // The customer already has B (2) and A (9) from an earlier session.
  const shopper = await apiShopper(playwright, origin);
  await addToCart(shopper, b.product_id, 2);
  await addToCart(shopper, a.product_id, 9);
  await shopper.request.dispose();

  await addFromProductPage(page, a.slug, 3); // guest: A x3, the same product as the customer's A
  expect((await getCart(page.context().request)).item_count).toBe(3);

  await signInViaApi(page.context().request, origin, shopper.customer);
  await page.goto("/cart");
  const merged = await getCart(page.context().request);
  const quantities = (id: number) =>
    merged.lines.filter((l) => l.product.product_id === id).map((l) => l.quantity);
  expect(quantities(b.product_id), "B untouched, no duplicate").toEqual([2]);
  expect(quantities(a.product_id), "A summed 9+3, capped at 10").toEqual([10]);
  await expect(page.getByLabel(`Quantity of ${a.name}`)).toHaveValue("10");
  await expect(page.getByLabel(`Quantity of ${b.name}`)).toHaveValue("2");
  await expect(cartLink(page, "Cart, 12 items")).toBeVisible();
  await expect(page.getByRole("link", { name: "Proceed to checkout" })).toBeVisible();
});

test("a guest cart adds a distinct product to the customer cart on sign-in", async ({
  page,
  playwright,
  baseURL,
  catalog,
}) => {
  const [a, b] = catalog.buyable;
  if (!a || !b) throw new Error("need two buyable products");
  const origin = baseURL ?? "";
  const shopper = await apiShopper(playwright, origin);
  await addToCart(shopper, b.product_id, 1);
  await shopper.request.dispose();
  await addFromProductPage(page, a.slug, 1);
  await signInViaApi(page.context().request, origin, shopper.customer);
  await page.goto("/cart");
  await expect(page.getByLabel(`Quantity of ${a.name}`)).toHaveValue("1");
  await expect(page.getByLabel(`Quantity of ${b.name}`)).toHaveValue("1");
  expect((await getCart(page.context().request)).lines).toHaveLength(2);
});
