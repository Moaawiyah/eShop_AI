// CW-08, AC-017, AC-018: order history, simulated tracking, cancellation, object-level access.
import { apiShopper, orderViaApi, send, usd } from "../support/commerce";
import { NOTICE } from "../support/checkout-ui";
import { expectNoExactStock } from "../support/checks";
import { expect, test } from "../support/fixtures";

test("the order list and detail show the timeline, with projected steps marked simulated", async ({
  signedInPage: page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const who = { request: page.context().request, baseURL: baseURL ?? "" };
  const number = await orderViaApi(who, item.product_id, 2);

  await page.goto("/account/orders");
  const row = page.getByRole("list", { name: "Orders" }).getByRole("listitem");
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("2 items");
  await expect(row).toContainText("Paid");
  await row.getByRole("link", { name: number }).click();

  await expect(page).toHaveURL(new RegExp(`/account/orders/${number}$`));
  await expect(page.getByRole("heading", { level: 1 })).toContainText(number);
  await expect(page.getByRole("note").filter({ hasText: NOTICE })).toBeVisible();
  await expect(page.getByRole("table", { name: "Items in this order" })).toContainText(item.name);
  await expect(page.getByRole("region", { name: "Shipping address" })).toContainText("Ada Tester");
  const detail = (await (await who.request.get(`/api/v1/orders/${number}`)).json()) as {
    subtotal_cents: number;
    total_cents: number;
  };
  expect(detail.subtotal_cents).toBe(item.price_cents * 2);
  const totals = page.locator("dl").filter({ hasText: "Subtotal" });
  await expect(totals).toContainText(usd(detail.subtotal_cents));
  await expect(totals.locator("div").last()).toContainText(usd(detail.total_cents));
  await expectNoExactStock(page);

  const timeline = page.getByRole("region", { name: "Tracking" });
  await expect(timeline).toContainText("Tracking is simulated; no real carrier is involved.");
  const steps = timeline.getByRole("listitem");
  const occurred = steps.filter({ hasText: "(completed)" });
  const projected = steps.filter({ hasText: "(upcoming)" });
  expect(await occurred.count(), "occurred events").toBeGreaterThan(0);
  expect(await projected.count(), "projected steps").toBeGreaterThan(0);
  for (const step of await projected.all()) {
    await expect(step).toContainText("Estimated — simulated tracking");
  }
});

test("a customer cancels an order and the cancel button disappears", async ({
  signedInPage: page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const number = await orderViaApi(
    { request: page.context().request, baseURL: baseURL ?? "" },
    item.product_id,
  );
  await page.goto(`/account/orders/${number}`);
  await page.getByRole("button", { name: "Cancel order" }).click();
  await page.getByRole("button", { name: "Keep order" }).click();
  await expect(page.getByRole("button", { name: "Cancel order" })).toBeVisible();

  await page.getByRole("button", { name: "Cancel order" }).click();
  await page.getByRole("button", { name: "Yes, cancel order" }).click();
  await expect(page.getByText("Your order was cancelled.")).toBeVisible();
  await expect(page.getByText("Cancelled", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
  await page.reload();
  await expect(page.getByText("Cancelled", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
});

test("another customer cannot see or cancel an order (AC-018)", async ({
  signedInPage: page,
  playwright,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const origin = baseURL ?? "";
  const owner = await apiShopper(playwright, origin);
  const number = await orderViaApi(owner, item.product_id);

  // The page streams (Suspense), so the HTTP status is already 200 when the 404 view is chosen.
  await page.goto(`/account/orders/${number}`);
  await expect(page.getByRole("heading", { name: "Order not found" })).toBeVisible();
  await expect(page.getByText(item.name)).toHaveCount(0);

  const other = { request: page.context().request, baseURL: origin };
  expect((await other.request.get(`/api/v1/orders/${number}`)).status()).toBe(404);
  expect((await send(other, "POST", `/api/v1/orders/${number}/cancel`)).status()).toBe(404);
  expect((await owner.request.get(`/api/v1/orders/${number}`)).status(), "still the owner's").toBe(200);
  const listed = (await (await other.request.get("/api/v1/orders")).json()) as { items: unknown[] };
  expect(listed.items).toHaveLength(0);
  await owner.request.dispose();
});

test("a guest is sent to sign in for the order pages", async ({ page }) => {
  for (const path of ["/account/orders", "/account/orders/ES-0000000000", "/checkout"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/sign-in\?next=/);
  }
});
