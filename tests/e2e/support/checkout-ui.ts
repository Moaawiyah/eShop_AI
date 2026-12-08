import { expect, type Page } from "@playwright/test";

import { ADDRESS, type Outcome } from "./commerce";

/** The simulated-payment notice every payment page shows (AC-013). */
export const NOTICE = /Payments are simulated\. No real payment is taken/;

/** Fills the "new address" fields of the checkout or address-book form. */
export async function fillAddress(page: Page, overrides: Partial<typeof ADDRESS> = {}) {
  const a = { ...ADDRESS, ...overrides };
  await page.getByLabel("Full name", { exact: true }).fill(a.full_name);
  await page.getByLabel("Address line 1", { exact: true }).fill(a.line1);
  await page.getByLabel("City", { exact: true }).fill(a.city);
  await page.getByLabel("State or region (optional)").fill(a.region);
  await page.getByLabel("Postal code", { exact: true }).fill(a.postal_code);
  await page.getByLabel("Country", { exact: true }).selectOption(a.country_code);
}

export async function chooseOutcome(page: Page, outcome: Outcome) {
  const label = { approved: /^Approved/, declined: /^Declined/, processing_error: /^Processing error/ };
  await page.getByRole("radio", { name: label[outcome] }).check();
}

/** Opens checkout with a new address, standard shipping and the chosen outcome. */
export async function prepareCheckout(page: Page, outcome: Outcome = "approved") {
  await page.goto("/checkout");
  await expect(page.getByRole("heading", { level: 1, name: "Checkout" })).toBeVisible();
  const useNew = page.getByRole("radio", { name: "Use a new address" });
  if (await useNew.count()) await useNew.check();
  await fillAddress(page);
  await page.getByRole("radio", { name: /^Standard shipping/ }).check();
  await chooseOutcome(page, outcome);
}

export const placeOrderButton = (page: Page) => page.getByRole("button", { name: "Place order" });

/** The order number shown on the confirmation page. */
export async function confirmedOrderNumber(page: Page): Promise<string> {
  await expect(page).toHaveURL(/\/checkout\/confirmation\/[A-Z0-9-]+$/);
  await expect(page.getByRole("heading", { name: "Thank you for your order" })).toBeVisible();
  const number = (await page.getByText(/Your order number is/).locator("span").innerText()).trim();
  expect(number).toMatch(/^[A-Z0-9-]+$/);
  return number;
}
