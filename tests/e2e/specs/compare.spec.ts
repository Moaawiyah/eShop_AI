// CW-04: comparison of products from one top-level category.
import { expectNoExactStock } from "../support/checks";
import { expect, test } from "../support/fixtures";

test("three products compare side by side with aligned specification rows", async ({
  page,
  catalog,
}) => {
  await page.goto(`/c/${catalog.category.slug}`);
  for (const product of catalog.compare) {
    await page.getByRole("button", { name: `Add to compare ${product.name}` }).click();
  }
  const tray = page.getByRole("region", { name: "Product comparison" });
  await expect(tray).toContainText("Compare (3 of 4)");
  await tray.getByRole("link", { name: "Compare now" }).click();

  await expect(page).toHaveURL(/\/compare\?products=/);
  await expect(page.getByRole("heading", { level: 1, name: "Compare products" })).toBeVisible();
  const table = page.getByRole("table");
  const header = table.getByRole("columnheader");
  await expect(header).toHaveCount(catalog.compare.length + 1);
  for (const product of catalog.compare) {
    await expect(header.getByRole("link", { name: product.name, exact: true })).toBeVisible();
  }

  const rows = table.locator("tbody tr");
  const count = await rows.count();
  expect(count).toBeGreaterThan(2);
  for (let index = 0; index < count; index += 1) {
    const row = rows.nth(index);
    await expect(row.getByRole("rowheader")).toHaveCount(1);
    await expect(row.getByRole("cell")).toHaveCount(catalog.compare.length);
  }
  await expectNoExactStock(page);

  await page.getByLabel("Highlight differences").check();
  await expect(page.getByText(/differs|different/i).first()).toBeVisible();
});

test("an invalid comparison link shows a message instead of a table", async ({ page }) => {
  await page.goto("/compare?products=only-one");
  await expect(page.getByRole("table")).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: "Compare products" })).toBeVisible();
});
