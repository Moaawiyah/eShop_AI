// AW-02 (import products from CSV) and AW-03 (retry a failed job), through the back office UI.
// The worker of the stack runs the jobs; every run uses its own category, source and GTINs.
import { randomInt } from "node:crypto";

import type { Page } from "@playwright/test";

import { createCategory, tag } from "../support/admin-data";
import { expect, test, type AdminWho } from "../support/admin-fixtures";

function gtin13(): string {
  const body = Array.from({ length: 12 }, () => randomInt(10));
  const sum = body.reduce(
    (total, digit, i) => total + digit * (i % 2 === 0 ? 1 : 3),
    0,
  );
  return [...body, (10 - (sum % 10)) % 10].join("");
}

function csv(rows: string[][]): string {
  const header = "external_id,name,brand,category,price_cents,gtin,mpn";
  return [header, ...rows.map((r) => r.join(","))].join("\n") + "\n";
}

/** The "Created" figure of an import's summary. */
const created = (page: Page) =>
  page.getByText("Created", { exact: true }).locator("xpath=..");

async function productsTagged(who: AdminWho, t: string): Promise<number> {
  const response = await who.request.get(
    `/api/v1/admin/products?q=${t}&page_size=1`,
  );
  expect(response.status()).toBe(200);
  return ((await response.json()) as { pagination: { total_items: number } })
    .pagination.total_items;
}

test("an administrator imports a CSV with a dry run, then re-imports it without duplicates (AW-02)", async ({
  page,
  api,
}) => {
  const category = await createCategory(api);
  const t = tag();
  const shared = gtin13();
  const file = csv([
    [
      `${t}-1`,
      `Import ${t} One`,
      `Brand${t}`,
      category.slug,
      "10000",
      shared,
      `M${t}1`,
    ],
    [
      `${t}-2`,
      `Import ${t} Two`,
      `Brand${t}`,
      category.slug,
      "20000",
      gtin13(),
      `M${t}2`,
    ],
    [
      `${t}-3`,
      `Import ${t} Three`,
      `Brand${t}`,
      category.slug,
      "30000",
      "",
      `M${t}3`,
    ],
    [
      `${t}-4`,
      `Import ${t} Bad`,
      `Brand${t}`,
      category.slug,
      "12.50",
      "",
      `M${t}4`,
    ],
    [
      `${t}-5`,
      `Import ${t} Repeat`,
      `Brand${t}`,
      category.slug,
      "40000",
      shared,
      `M${t}5`,
    ],
  ]);
  const upload = async () => {
    await page.goto("/admin/imports");
    await expect(
      page.getByRole("heading", { name: "Imports", level: 1 }),
    ).toBeVisible();
    await page.getByLabel(/Product file/).setInputFiles({
      name: `products-${t}.csv`,
      mimeType: "text/csv",
      buffer: Buffer.from(file),
    });
    await page.getByLabel("Source name").fill(`e2e-${t}`);
    await page.getByRole("button", { name: "Check file" }).click();
  };

  await upload();
  const issues = page.getByRole("table", {
    name: "Rows with problems and duplicates",
  });
  await expect(issues).toBeVisible();
  await expect(
    issues.getByText("price_cents must be a whole number of cents"),
  ).toBeVisible();
  await expect(issues.getByRole("cell", { name: "Duplicate" })).toBeVisible();
  await expect(page.getByText("Nothing has been imported yet.")).toBeVisible();
  expect(await productsTagged(api, t), "the dry run writes nothing").toBe(0);

  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page).toHaveURL(/\/admin\/imports\/\d+$/);
  await expect
    .poll(
      async () => {
        await page.reload();
        return page.getByText("Partially succeeded").first().isVisible();
      },
      { timeout: 60_000 },
    )
    .toBe(true);
  await expect(created(page)).toContainText("3");
  await expect(page.getByRole("table", { name: "Row errors" })).toContainText(
    "price_cents",
  );
  expect(await productsTagged(api, t)).toBe(3);

  // The same file again: nothing is created, the three products are unchanged.
  await upload();
  await expect(page.getByText("Check result for")).toBeVisible();
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page).toHaveURL(/\/admin\/imports\/\d+$/);
  await expect
    .poll(
      async () => {
        await page.reload();
        return page.getByText("Partially succeeded").first().isVisible();
      },
      { timeout: 60_000 },
    )
    .toBe(true);
  await expect(created(page)).toContainText("0");
  expect(await productsTagged(api, t), "no duplicates").toBe(3);
});

test("a failed import can be retried as a linked attempt (AW-03)", async ({
  page,
}) => {
  const t = tag();
  await page.goto("/admin/imports");
  await page.getByLabel(/Product file/).setInputFiles({
    name: `bad-${t}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(
      csv([
        [`${t}-1`, `Import ${t}`, "Brand", "no-such-category", "100", "", ""],
      ]),
    ),
  });
  await page.getByLabel("Source name").fill(`e2e-${t}`);
  await page.getByRole("button", { name: "Check file" }).click();
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page).toHaveURL(/\/admin\/imports\/\d+$/);
  const original = new URL(page.url()).pathname;
  await expect
    .poll(
      async () => {
        await page.reload();
        return page.getByRole("button", { name: "Retry import" }).isVisible();
      },
      { timeout: 60_000 },
    )
    .toBe(true);
  await expect(page.getByText("Failed", { exact: true }).first()).toBeVisible();

  await page.getByRole("button", { name: "Retry import" }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Retry import" })
    .click();
  await expect(page.getByText("Retried by")).toBeVisible();
  await page.goto("/admin/imports?status=failed");
  const id = original.split("/").pop();
  await expect(
    page.getByRole("link", { name: new RegExp(`^#${id} bad-${t}`) }),
  ).toBeVisible();
  // The retry runs the same file again and fails again: both are in the failed history.
  await expect
    .poll(
      async () => {
        await page.reload();
        return page.getByText(`retry of #${id}`).isVisible();
      },
      { timeout: 60_000 },
    )
    .toBe(true);
});
