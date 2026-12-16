// SHOP-061: probable duplicates (FR-IMP-009) are held for review, never merged, and only the failed or
// released records are retried (FR-IMP-017). Every run uses its own brand, category and source.
import type { Page } from "@playwright/test";

import { createCategory, tag } from "../support/admin-data";
import { expectNoSeriousViolations, useTheme } from "../support/a11y";
import { expectNoHorizontalOverflow } from "../support/checks";
import { expect, test, type AdminWho } from "../support/admin-fixtures";

// Each test waits for the worker several times (poll interval, then the run).
test.describe.configure({ timeout: 150_000 });

const HEADER = "external_id,name,brand,category,price_cents,gtin,mpn";

async function productsTagged(who: AdminWho, t: string): Promise<number> {
  const response = await who.request.get(
    `/api/v1/admin/products?q=${t}&page_size=1`,
  );
  expect(response.status()).toBe(200);
  return ((await response.json()) as { pagination: { total_items: number } })
    .pagination.total_items;
}

/** Upload a file through the UI, confirm it and wait on its page until it has finished. */
async function importFile(
  page: Page,
  source: string,
  rows: string[],
): Promise<string> {
  await page.goto("/admin/imports");
  await page.getByLabel(/Product file/).setInputFiles({
    name: `${source}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from([HEADER, ...rows].join("\n") + "\n"),
  });
  await page.getByLabel("Source name").fill(source);
  await page.getByRole("button", { name: "Check file" }).click();
  await expect(page.getByText("Check result for")).toBeVisible();
  return source;
}

async function confirmAndWait(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page).toHaveURL(/\/admin\/imports\/\d+$/);
  await expect
    .poll(
      async () => {
        await page.reload();
        return page
          .getByText(/^(Succeeded|Partially succeeded)$/)
          .first()
          .isVisible();
      },
      { timeout: 60_000 },
    )
    .toBe(true);
}

test("a look-alike product is held, released by a person and imported by a record retry", async ({
  page,
  api,
}) => {
  const category = await createCategory(api);
  const t = tag();
  const brand = `Brand${t}`;
  const row = (id: string, name: string, price: string, mpn: string) =>
    [id, name, brand, category.slug, price, "", mpn].join(",");

  await importFile(page, `e2e-a-${t}`, [
    row(`${t}-1`, `Acme ${t} Pro Laptop 15 Inch`, "100000", `A${t}`),
  ]);
  await confirmAndWait(page);
  expect(await productsTagged(api, t)).toBe(1);

  // The dry run already shows what an import would hold; nothing is written.
  await importFile(page, `e2e-b-${t}`, [
    row(`${t}-10`, `Acme ${t} Pro Laptop 15 Inch 2026`, "99000", `B${t}1`),
    row(`${t}-11`, `Zephyr ${t} Gaming Notebook`, "150000", `B${t}2`),
    row(`${t}-12`, `Broken ${t}`, "12.50", `B${t}3`),
  ]);
  const held = page.getByRole("table", { name: "Rows held for review" });
  await expect(held).toContainText(`Acme ${t} Pro Laptop 15 Inch 2026`);
  expect(await productsTagged(api, t)).toBe(1);
  await confirmAndWait(page);
  const original = new URL(page.url()).pathname;
  expect(
    await productsTagged(api, t),
    "the look-alike is held, not imported or merged",
  ).toBe(2);

  const review = page
    .getByRole("region", { name: /Probable duplicates/ })
    .or(page.getByLabel("Probable duplicates"));
  const candidate = review.getByRole("table", { name: /Row 2/ });
  await expect(candidate).toContainText(`Acme ${t} Pro Laptop 15 Inch`);
  await expect(candidate).toContainText("$990.00");
  await expect(candidate).toContainText("$1,000.00");
  await expect(
    page.getByText("1 waiting for a decision.", { exact: false }),
  ).toBeVisible();

  // "Duplicate" keeps the row skipped; the decision can still be changed to release it.
  await page
    .getByRole("button", { name: "Duplicate, row 2", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Duplicate, row 2", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page
    .getByRole("button", { name: "Not a duplicate, row 2", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Not a duplicate, row 2", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(
    page.getByText("Every probable duplicate has a decision."),
  ).toBeVisible();

  // Retry only the failed and the released rows: the succeeded product is not processed again.
  await page.getByRole("button", { name: "Retry failed records" }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Retry records" })
    .click();
  await expect(page.getByText("Retried by")).toBeVisible();
  const retryHref = await page
    .getByRole("link", { name: /^#\d+$/ })
    .last()
    .getAttribute("href");
  expect(retryHref).toMatch(/^\/admin\/imports\/\d+$/);
  await page.goto(retryHref!);
  await expect
    .poll(
      async () => {
        await page.reload();
        return page
          .getByText(/^(Succeeded|Partially succeeded)$/)
          .first()
          .isVisible();
      },
      { timeout: 60_000 },
    )
    .toBe(true);
  await expect(
    page.getByText("Created", { exact: true }).locator("xpath=.."),
  ).toContainText("1");
  await expect(
    page.getByText("Rows", { exact: true }).locator("xpath=.."),
  ).toContainText("2");
  expect(await productsTagged(api, t), "the released row was imported").toBe(3);

  // The decision is final once a retry took the row over, and there is nothing left to retry.
  await page.goto(original);
  await expect(
    page.getByRole("button", { name: "Not a duplicate, row 2", exact: true }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Retry failed records" }),
  ).toHaveCount(0);
});

test("a confirmed duplicate stays skipped", async ({ page, api }) => {
  const category = await createCategory(api);
  const t = tag();
  const brand = `Brand${t}`;
  const row = (id: string, name: string, mpn: string) =>
    [id, name, brand, category.slug, "50000", "", mpn].join(",");

  await importFile(page, `e2e-c-${t}`, [
    row(`${t}-1`, `Contoso ${t} Phone 128 GB`, `C${t}`),
  ]);
  await confirmAndWait(page);
  await importFile(page, `e2e-d-${t}`, [
    row(`${t}-9`, `Contoso ${t} Phone 128 GB Black`, `D${t}`),
  ]);
  await confirmAndWait(page);
  await page
    .getByRole("button", { name: "Duplicate, row 2", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Duplicate, row 2", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  // The pointer still rests on the pressed button: scan the resting state, not its hover.
  await page.mouse.move(0, 0);
  // The review section is accessible (light and dark) and does not overflow the page.
  await expectNoHorizontalOverflow(page);
  await expectNoSeriousViolations(page);
  await useTheme(page, "dark");
  await page.reload();
  await expect(page.getByRole("table", { name: "Row 2" })).toBeVisible();
  await expectNoSeriousViolations(page);
  // Nothing failed and nothing was released, so there is no record retry to offer.
  await expect(
    page.getByRole("button", { name: "Retry failed records" }),
  ).toHaveCount(0);
  expect(await productsTagged(api, t)).toBe(1);
});
