// AW-04 (price history part), AC-025: a price change made by an import appears in the price history
// with old and new price in USD, its source and a timestamp, and the per-product filter narrows it.
// Simulated prices (SHOP-059) cannot be produced before the simulator exists; the "Simulated" label
// is covered by the component tests.
import { expectNoSeriousViolations } from "../support/a11y";
import { createCategory, tag } from "../support/admin-data";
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
