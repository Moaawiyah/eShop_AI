// AC-008: filters, sorting and pagination keep their state in the URL.
import { expect, test } from "../support/fixtures";
import { cardPricesCents, openFilters, resultTotal } from "../support/listing";

test("brand filter updates URL, results and facet counts; reload and back keep state", async ({
  page,
  catalog,
}) => {
  await page.goto(`/c/${catalog.category.slug}`);
  const before = await resultTotal(page);
  expect(before).toBe(catalog.category.total);

  const filters = await openFilters(page);
  const brand = filters.scope.getByRole("checkbox", { name: new RegExp(`^${catalog.brand.name}\\b`) });
  await expect(brand).toBeEnabled();
  await brand.click();
  await expect(page).toHaveURL(new RegExp(`brand=${catalog.brand.slug}`));
  await expect.poll(() => resultTotal(page)).toBe(catalog.brand.inCategory);
  expect(catalog.brand.inCategory).toBeLessThan(before);
  await expect(filters.scope.getByRole("checkbox", { name: new RegExp(`^${catalog.brand.name}\\b`) })).toBeChecked();
  await filters.close();
  await expect(page.getByRole("region", { name: "Active filters" })).toContainText(catalog.brand.name);

  await page.reload();
  await expect(page).toHaveURL(new RegExp(`brand=${catalog.brand.slug}`));
  expect(await resultTotal(page)).toBe(catalog.brand.inCategory);

  await page.goBack();
  await expect(page).not.toHaveURL(/brand=/);
  await expect.poll(() => resultTotal(page)).toBe(before);
});

test("price range and availability filters narrow the results", async ({ page, catalog }) => {
  await page.goto(`/search?q=${encodeURIComponent(catalog.bulk.term)}`);
  const all = await resultTotal(page);
  expect(all).toBe(catalog.bulk.total);

  const filters = await openFilters(page);
  await filters.scope.getByLabel(/^Min/).first().fill("500");
  await filters.scope.getByRole("button", { name: "Apply" }).first().click();
  await expect(page).toHaveURL(/price_min_cents=50000/);
  await expect.poll(() => resultTotal(page)).toBeLessThan(all);
  const narrowed = await resultTotal(page);
  await filters.close();
  for (const cents of await cardPricesCents(page)) expect(cents).toBeGreaterThanOrEqual(50000);

  const again = await openFilters(page);
  const inStock = again.scope.getByRole("checkbox", { name: /^In stock/ });
  await inStock.click();
  await expect(page).toHaveURL(/availability=in_stock/);
  await expect.poll(() => resultTotal(page)).toBeLessThanOrEqual(narrowed);
  await again.close();
  await expect(page.getByRole("region", { name: "Active filters" })).toBeVisible();

  await page.getByRole("link", { name: "Clear all" }).click();
  await expect(page).not.toHaveURL(/price_min_cents|availability=/);
  await expect.poll(() => resultTotal(page)).toBe(all);
});

test("sorting by price ascending gives non-decreasing prices", async ({ page, catalog }) => {
  await page.goto(`/search?q=${encodeURIComponent(catalog.bulk.term)}`);
  await page.getByLabel("Sort by").selectOption("price_asc");
  await expect(page).toHaveURL(/sort=price_asc/);
  await expect.poll(async () => (await cardPricesCents(page)).length).toBeGreaterThan(1);
  const prices = await cardPricesCents(page);
  expect(prices).toEqual([...prices].sort((a, b) => a - b));

  await page.getByLabel("Sort by").selectOption("price_desc");
  await expect(page).toHaveURL(/sort=price_desc/);
  await expect.poll(async () => (await cardPricesCents(page))[0]).toBeGreaterThanOrEqual(
    prices[prices.length - 1] ?? 0,
  );
  const desc = await cardPricesCents(page);
  expect(desc).toEqual([...desc].sort((a, b) => b - a));
});

test("pagination moves between pages and keeps the query", async ({ page, catalog }) => {
  await page.goto(`/search?q=${encodeURIComponent(catalog.bulk.term)}`);
  const nav = page.getByRole("navigation", { name: "Pagination" });
  await expect(nav).toBeVisible();
  const firstPage = await page.locator("article h3").allInnerTexts();
  expect(firstPage).toHaveLength(12);

  await nav.getByRole("link", { name: "Next" }).click();
  await expect(page).toHaveURL(/page=2/);
  await expect(page).toHaveURL(new RegExp(`q=${catalog.bulk.term}`));
  await expect(nav.getByRole("link", { name: "Page 2" })).toHaveAttribute("aria-current", "page");
  const secondPage = await page.locator("article h3").allInnerTexts();
  expect(secondPage.length).toBeGreaterThan(0);
  expect(secondPage.filter((n) => firstPage.includes(n))).toEqual([]);

  await page.goto(`/search?q=${encodeURIComponent(catalog.bulk.term)}&page=999`);
  await expect(page.getByRole("heading", { name: "That page is out of range" })).toBeVisible();
});
