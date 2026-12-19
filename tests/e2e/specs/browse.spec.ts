// CW-02, CW-03, AC-007 to AC-009: home, category, search, empty and 404 states.
import { expectNoCardFields, expectNoExactStock } from "../support/checks";
import { expect, test } from "../support/fixtures";

const productCards = (page: import("@playwright/test").Page) => page.locator("article");

test("home shows the categories and navigates to a category page", async ({
  page,
  catalog,
}) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.locator("main").getByRole("link", { name: catalog.category.name }).first().click();
  await expect(page).toHaveURL(new RegExp(`/c/${catalog.category.slug}$`));
  await expect(page.getByRole("heading", { level: 1, name: catalog.category.name })).toBeVisible();
  await expect(productCards(page).first()).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /\d+ products?/ })).toContainText(
    String(catalog.category.total),
  );
  await expectNoCardFields(page);
});

test("the home product shelf switches order with pointer and keyboard", async ({ page }) => {
  await page.goto("/");
  const tabs = page.getByRole("tablist", { name: "Sort products" });
  await expect(page.getByRole("list", { name: "New", exact: true })).toBeVisible();

  await tabs.getByRole("tab", { name: "Lowest price" }).click();
  const cheapest = page.getByRole("list", { name: "Lowest price" });
  await expect(cheapest.getByRole("article").first()).toBeVisible();
  await expect(page.getByRole("list", { name: "New", exact: true })).toBeHidden();

  await page.keyboard.press("ArrowLeft");
  await expect(tabs.getByRole("tab", { name: "Top rated" })).toBeFocused();
  await expect(page.getByRole("list", { name: "Top rated" })).toBeVisible();
});

test("a product card opens the product page", async ({ page, catalog }) => {
  await page.goto(`/c/${catalog.category.slug}`);
  await page.getByRole("link", { name: catalog.product.name, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/p/${catalog.product.slug}$`));
  await expect(page.getByRole("heading", { level: 1, name: catalog.product.name })).toBeVisible();
});

test("search finds a seeded term and shows result counts", async ({ page, catalog }) => {
  await page.goto("/");
  await page.getByRole("searchbox", { name: "Search products" }).fill(catalog.search.term);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(/\/search\?q=/);
  await expect(page.getByRole("status").filter({ hasText: /products?/ })).toContainText(
    catalog.search.total === 1 ? "1 product" : String(catalog.search.total),
  );
  await expect(productCards(page).first()).toBeVisible();
  await expectNoExactStock(page);
});

test("search without matches shows the empty state", async ({ page }) => {
  await page.goto("/search?q=zzqxjv-no-such-product");
  await expect(page.getByRole("heading", { name: /No products match/ })).toBeVisible();
  await expect(productCards(page)).toHaveCount(0);
});

test("an unknown product shows the not-found page", async ({ page }) => {
  await page.goto("/p/no-such-product-slug");
  await expect(page.getByRole("heading", { name: /not found/i })).toBeVisible();
  await expect(page.getByRole("link", { name: /home|continue|back/i }).first()).toBeVisible();
});

test("an unknown category shows the not-found page", async ({ page }) => {
  await page.goto("/c/no-such-category");
  await expect(page.getByRole("heading", { name: /not found/i })).toBeVisible();
});
