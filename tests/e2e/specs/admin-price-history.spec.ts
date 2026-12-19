// AW-04 (price history part), AC-025: a price change made by an import or in the product editor
// appears in the price history with old and new price in USD, its source and a timestamp, and the
// per-product filter narrows it.
// Simulated prices (SHOP-059) cannot be produced before the simulator exists; the "Simulated" label
// is covered by the component tests.
import { expectNoSeriousViolations } from "../support/a11y";
import { createCategory, createProduct, retire, tag } from "../support/admin-data";
import { csvOf, importCsv } from "../support/admin-jobs";
import { expect, test } from "../support/admin-fixtures";

test("a price change from an import is listed with old and new price and filterable per product (AW-04)", async ({
  page,
  api,
}) => {
  const category = await createCategory(api);
  const t = tag();
  const source = `e2e-${t}`;
  const row = (priceCents: number) =>
    csvOf([
      {
        externalId: `${t}-1`,
        name: `Priced ${t}`,
        category: category.slug,
        priceCents,
      },
    ]);
  const first = await importCsv(api, row(10000), source, `price-${t}-a.csv`);
  await expect
    .poll(
      async () =>
        (
          (await (
            await api.request.get(`/api/v1/admin/imports/${first.importId}`)
          ).json()) as { status: string }
        ).status,
      { timeout: 60_000, intervals: [1000] },
    )
    .toBe("succeeded");
  const second = await importCsv(api, row(12550), source, `price-${t}-b.csv`);
  await expect
    .poll(
      async () =>
        (
          (await (
            await api.request.get(`/api/v1/admin/imports/${second.importId}`)
          ).json()) as { status: string }
        ).status,
      { timeout: 60_000, intervals: [1000] },
    )
    .toBe("succeeded");

  const found = (await (
    await api.request.get(
      `/api/v1/admin/products?q=${encodeURIComponent(`Priced ${t}`)}&page_size=1`,
    )
  ).json()) as { items: { id: number }[] };
  const productId = found.items[0]?.id;
  expect(productId).toBeDefined();

  await page.goto("/admin/price-history");
  await expect(
    page.getByRole("heading", { name: "Price history", level: 1 }),
  ).toBeVisible();
  await page.getByLabel("Product ID").fill(String(productId));
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page).toHaveURL(new RegExp(`product_id=${productId}`));
  const rows = page
    .getByRole("table", { name: "Price changes, newest first" })
    .locator("tbody tr");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("$100.00");
  await expect(rows.first()).toContainText("$125.50");
  await expect(rows.first()).toContainText(source);
  await expect(rows.first()).not.toContainText("Simulated");
  await expectNoSeriousViolations(page);

  await page.goto(
    `/admin/price-history?product_id=${productId}&simulated=true`,
  );
  await expect(page.getByText("No price changes found")).toBeVisible();
});

test("a price edited in the back office is listed exactly once, and an unchanged price never (AC-025)", async ({
  page,
  api,
}) => {
  const category = await createCategory(api);
  const product = await createProduct(api, category.id); // 49.99
  try {
    await page.goto(`/admin/products/${product.id}`);
    await page.getByLabel("Price", { exact: true }).fill("59.49");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Changes saved.")).toBeVisible();

    const rows = page
      .getByRole("table", { name: "Price changes, newest first" })
      .locator("tbody tr");
    await page.goto(`/admin/price-history?product_id=${product.id}`);
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("$49.99");
    await expect(rows.first()).toContainText("$59.49");
    await expect(rows.first()).toContainText("admin");

    // Saving another field keeps the price: no second record.
    await page.goto(`/admin/products/${product.id}`);
    await page.getByLabel("Description").fill("Edited without a price change.");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Changes saved.")).toBeVisible();
    await page.goto(`/admin/price-history?product_id=${product.id}`);
    await expect(rows).toHaveCount(1);
    await expectNoSeriousViolations(page);
  } finally {
    await retire(api, product, category);
  }
});
