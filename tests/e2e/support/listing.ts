import { expect, type Locator, type Page } from "@playwright/test";

/** Result summary line ("15 products · showing 1–12"). */
export const summary = (page: Page): Locator =>
  page.getByRole("status").filter({ hasText: /^(\d[\d,]* products?|Showing the)/ }).first();

/** Number of products in the summary line. */
export async function resultTotal(page: Page): Promise<number> {
  const text = (await summary(page).innerText()).replace(/,/g, "");
  if (/^1 product/.test(text)) return 1;
  const match = text.match(/(\d+) (?:products|most relevant)/);
  if (!match?.[1]) throw new Error(`unexpected result summary: ${text}`);
  return Number(match[1]);
}

/** Current prices (cents) of the product cards in page order. */
export async function cardPricesCents(page: Page): Promise<number[]> {
  const texts = await page
    .locator("article")
    .locator("p", { hasText: "Price:" })
    .locator("span.font-semibold")
    .allInnerTexts();
  return texts.map((t) => Math.round(Number(t.replace(/[$,]/g, "")) * 100));
}

/**
 * The filter controls: the sidebar on desktop, the drawer below `lg`.
 * Returns the container to search in and a function that closes the drawer.
 */
export async function openFilters(
  page: Page,
): Promise<{ scope: Locator; close: () => Promise<void> }> {
  const trigger = page.getByRole("button", { name: /^Filters/ });
  if (await trigger.isVisible()) {
    await trigger.click();
    const dialog = page.getByRole("dialog", { name: "Filters" });
    await expect(dialog).toBeVisible();
    return {
      scope: dialog,
      close: async () => {
        await dialog.getByRole("button", { name: "Show results" }).click();
        await expect(dialog).toBeHidden();
      },
    };
  }
  return { scope: page.getByRole("complementary", { name: "Filters" }), close: async () => {} };
}
