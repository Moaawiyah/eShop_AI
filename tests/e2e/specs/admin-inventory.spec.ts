// AW-05: inventory filters, stock adjustment with a reason, movement history, availability categories.
import {
  adjustStock,
  createCategory,
  createProduct,
  retire,
  type OwnCategory,
  type OwnProduct,
} from "../support/admin-data";
import { expect, send, test } from "../support/admin-fixtures";
import { expectNoExactStock } from "../support/checks";

type Fixture = { category: OwnCategory; product: OwnProduct };

test.describe("inventory", () => {
  let own: Fixture;

  test.beforeEach(async ({ api }) => {
    const category = await createCategory(api);
    own = { category, product: await createProduct(api, category.id, { activate: true }) };
  });
  test.afterEach(async ({ api }) => {
    await retire(api, own.product, own.category);
  });

  const availability = async (page: import("@playwright/test").Page, expected: string) => {
    await expect(async () => {
      const response = await page.request.get(`/api/v1/products/${own.product.slug}`);
      expect(((await response.json()) as { availability: string }).availability).toBe(expected);
    }).toPass();
  };

  test("filters low stock, adjusts with a reason, records history and moves the storefront category (AW-05)", async ({
    page,
    api,
  }) => {
    const { product } = own;
    const listed = await api.request.get(`/api/v1/admin/inventory?q=${product.sku}`);
    expect(listed.status(), await listed.text()).toBe(200);
    const stock = await listed.json();
    const threshold = (stock as { items: { low_stock_threshold: number }[] }).items[0]?.low_stock_threshold ?? 5;
    expect(threshold).toBeGreaterThan(0);

    // Out of stock at first; a small receipt makes it a low-stock product.
    await adjustStock(api, product.id, threshold);
    await page.goto("/admin/inventory");
    await expect(page.getByRole("heading", { name: "Inventory", level: 1 })).toBeVisible();
    await page.getByLabel("Name or SKU").fill(product.sku);
    await page.getByLabel("Stock status").selectOption("low_stock");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page).toHaveURL(/status=low_stock/);
    const table = page.getByRole("table", { name: "Stock levels" });
    await expect(table.getByRole("row", { name: new RegExp(product.sku) })).toContainText("Low stock");

    // Without the text filter, every row of the low-stock view is a low-stock row.
    await page.goto("/admin/inventory?status=low_stock");
    const badges = table.locator("tbody tr");
    expect(await badges.count()).toBeGreaterThan(0);
    for (const row of await badges.all()) await expect(row).toContainText("Low stock");
    await availability(page, "low_stock");

    // Adjust through the dialog: a reason is required.
    await page.goto(`/admin/inventory?q=${product.sku}&status=all`);
    const row = table.getByRole("row", { name: new RegExp(product.sku) });
    await row.getByRole("button", { name: /Adjust/ }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByLabel("Change (units)").fill("20");
    await expect(dialog.getByRole("button", { name: "Save adjustment" })).toBeDisabled();
    await expect(dialog).toContainText("Choose a reason to continue.");
    await dialog.getByLabel("Reason (required)").selectOption("received");
    await dialog.getByLabel("Note (optional)").fill("e2e delivery");
    await expect(dialog).toContainText(`Resulting quantity: ${threshold + 20}`);
    await dialog.getByRole("button", { name: "Save adjustment" }).click();
    await expect(dialog).toBeHidden();
    await expect(row).toContainText("In stock");
    await expect(row.getByRole("cell").nth(0)).toHaveText(String(threshold + 20));
    await availability(page, "in_stock");

    // Stock cannot go negative: the dialog explains it and refuses to save.
    await row.getByRole("button", { name: /Adjust/ }).click();
    await dialog.getByLabel("Change (units)").fill(`-${threshold + 21}`);
    await dialog.getByLabel("Reason (required)").selectOption("lost");
    await expect(dialog).toContainText("That would take stock below zero.");
    await expect(dialog.getByRole("button", { name: "Save adjustment" })).toBeDisabled();
    await dialog.getByRole("button", { name: "Cancel" }).click();

    // The server refuses it too, with a stable problem code (not reachable through the form).
    const refused = await send(api, "POST", `/api/v1/admin/inventory/${product.id}/adjustments`, {
      delta: -(threshold + 21),
      reason: "lost",
    });
    expect(refused.status()).toBe(409);
    expect(((await refused.json()) as { code: string }).code).toBe("stock_would_be_negative");

    // Remove everything: out of stock, and the storefront follows.
    await row.getByRole("button", { name: /Adjust/ }).click();
    await dialog.getByLabel("Change (units)").fill(`-${threshold + 20}`);
    await dialog.getByLabel("Reason (required)").selectOption("damaged");
    await dialog.getByRole("button", { name: "Save adjustment" }).click();
    await expect(dialog).toBeHidden();
    await expect(row).toContainText("Out of stock");
    await availability(page, "out_of_stock");
    await page.goto(`/p/${product.slug}`);
    await expect(page.getByText("Out of stock").first()).toBeVisible();
    await expectNoExactStock(page);

    // The history lists the three movements with signs, reasons and the note.
    await page.goto(`/admin/inventory?q=${product.sku}&status=all`);
    await row.getByRole("link", { name: /History/ }).click();
    await expect(page.getByRole("heading", { name: /Stock history/, level: 1 })).toBeVisible();
    const history = page.getByRole("table", { name: /Stock movements/ });
    await expect(history.getByRole("row").filter({ hasText: "+20" })).toContainText("Received");
    await expect(history.getByRole("row").filter({ hasText: "e2e delivery" })).toHaveCount(1);
    await expect(history.getByRole("row").filter({ hasText: `-${threshold + 20}` })).toContainText("Damaged");
    await expect(history.getByRole("row").filter({ hasText: `+${threshold}` })).toHaveCount(1);
  });
});
