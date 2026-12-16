import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, type Locator, type Page } from "@playwright/test";

export const LAPTOP_QUERY = "I need a laptop for video editing under $1,500";
export const BUDGET_CENTS = 150_000;

export const composer = (page: Page): Locator => page.getByLabel("Ask the shopping assistant");

export const productCards = (page: Page): Locator =>
  page.getByRole("list", { name: "Recommended products" }).getByRole("article");

/** The explanation text of each assistant turn. */
export const assistantTexts = (page: Page): Locator =>
  page.getByRole("log", { name: "Conversation" }).getByTestId("assistant-text");

/** Sends a message with the keyboard, as a customer would. */
export async function ask(page: Page, text: string): Promise<void> {
  const box = composer(page);
  await box.click();
  await box.fill(text);
  await box.press("Enter");
}

/** `$1,299.99` to integer cents (cards and product pages share one formatter). */
export function toCents(text: string): number {
  const match = /\$([\d,]+)\.(\d{2})/.exec(text);
  if (!match) throw new Error(`not a price: ${text}`);
  return Number(match[1]?.replace(/,/g, "")) * 100 + Number(match[2]);
}

/** The current price shown by the shared price component (not the struck list price). */
export function currentPrice(scope: Locator): Locator {
  return scope.locator("p:has(> span.sr-only:text-is('Price:')) > span.tabular-nums").first();
}

/** Saves a screenshot when `E2E_SCREENSHOT_DIR` is set (acceptance evidence). */
export async function shoot(page: Page, name: string): Promise<void> {
  const dir = process.env.E2E_SCREENSHOT_DIR;
  if (!dir) return;
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: join(dir, `${name}.png`), fullPage: true });
}

export async function expectAnswered(page: Page, turns: number): Promise<void> {
  await expect(assistantTexts(page)).toHaveCount(turns);
}
