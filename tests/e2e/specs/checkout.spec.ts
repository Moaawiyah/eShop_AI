// CW-07, AC-012, AC-013, AC-014, AC-029: simulated checkout in the browser.
import { addToCart, getCart, usd } from "../support/commerce";
import {
  confirmedOrderNumber,
  NOTICE,
  placeOrderButton,
  prepareCheckout,
} from "../support/checkout-ui";
import { expectNoCardFields, expectNoExactStock } from "../support/checks";
import { expect, test } from "../support/fixtures";

test("an approved order shows the confirmation, tracking and the simulated-payment notice", async ({
  signedInPage: page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const who = { request: page.context().request, baseURL: baseURL ?? "" };
  await addToCart(who, item.product_id, 2);

  await prepareCheckout(page);
  await expect(page.getByRole("note").filter({ hasText: NOTICE })).toBeVisible();
  await expectNoCardFields(page); // AC-013
  await expectNoExactStock(page); // AC-029
  const summary = page.getByRole("region", { name: "Order summary" });
  await expect(summary).toContainText(usd(item.price_cents * 2));
  await placeOrderButton(page).click();

  const number = await confirmedOrderNumber(page);
  await expect(page.getByText(/Simulated tracking number:/)).toContainText(/[A-Z0-9-]{6,}/);
  await expect(page.getByRole("note").filter({ hasText: NOTICE })).toBeVisible();
  await expect(page.getByRole("cell", { name: "2", exact: true })).toBeVisible();
  await expectNoCardFields(page);
  await expectNoExactStock(page);

  // The cart is emptied; the order is recorded and paid.
  expect((await getCart(who.request)).item_count).toBe(0);
  await page.getByRole("link", { name: "View order and tracking" }).click();
  await expect(page).toHaveURL(new RegExp(`/account/orders/${number}$`));
  await expect(page.getByRole("heading", { level: 1 })).toContainText(number);
  await expect(page.getByText("Paid", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("note").filter({ hasText: NOTICE })).toBeVisible();
  await expectNoExactStock(page);
  await page.goto("/account/orders");
  await expect(page.getByRole("link", { name: number })).toBeVisible();
});

for (const [outcome, text] of [
  ["declined", /The simulated payment was declined/],
  ["processing_error", /The simulated payment hit a processing error/],
] as const) {
  test(`a ${outcome} payment keeps the cart and an approved retry succeeds (AC-012)`, async ({
    signedInPage: page,
    baseURL,
    catalog,
  }) => {
    const [item] = catalog.buyable;
    if (!item) throw new Error("no buyable product");
    const who = { request: page.context().request, baseURL: baseURL ?? "" };
    await addToCart(who, item.product_id, 1);

    await prepareCheckout(page, outcome);
    await placeOrderButton(page).click();
    const failure = page.getByRole("alert").filter({ hasText: "Payment not completed" });
    await expect(failure).toBeVisible();
    await expect(failure).toContainText(text);
    await expect(page).toHaveURL(/\/checkout$/);
    expect((await getCart(who.request)).item_count, "cart kept").toBe(1);

    const orders = (await (await who.request.get("/api/v1/orders")).json()) as {
      items: { status: string }[];
    };
    expect(orders.items.map((o) => o.status)).toEqual(["payment_failed"]);

    await failure.getByRole("button", { name: "Try again" }).click();
    await expect(failure).toBeHidden();
    await page.getByRole("radio", { name: /^Approved/ }).check();
    await placeOrderButton(page).click();
    await confirmedOrderNumber(page);
    expect((await getCart(who.request)).item_count).toBe(0);
  });
}

test("checkout validates the address before placing an order", async ({
  signedInPage: page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  await addToCart({ request: page.context().request, baseURL: baseURL ?? "" }, item.product_id, 1);
  await page.goto("/checkout");
  await placeOrderButton(page).click();
  await expect(page.getByText("Please correct the highlighted fields.").first()).toBeVisible();
  await expect(page).toHaveURL(/\/checkout$/);
});
