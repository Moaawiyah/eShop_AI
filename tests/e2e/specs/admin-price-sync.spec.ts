// AW-04 (review price synchronization) with the seeded price simulator and the worker of the stack.
// The stack's worker and backend limit the sync to the product source `e2e-price-sync` (see
// compose.e2e.yaml), so the demo catalog the storefront specs use keeps its prices. Prices are simulated.
import { execFile } from "node:child_process";
import { promisify } from "node:util";

import type { Page } from "@playwright/test";

import { createCategory, tag } from "../support/admin-data";
import { expect, test, type AdminWho } from "../support/admin-fixtures";
import { send } from "../support/commerce";

const run = promisify(execFile);
const SOURCE = "e2e-price-sync";
const PRICE_SYNC = "/api/v1/admin/price-sync";

type Held = {
  id: number;
  product_id: number;
  product_name: string;
  old_cents: number;
  proposed_cents: number;
  status: string;
  simulated: boolean;
};

function csv(t: string, category: string): string {
  const rows = Array.from({ length: 60 }, (_, n) =>
    [
      `${t}-${n}`,
      `Price ${t} ${n}`,
      `Brand${t}`,
      category,
      10000 + n * 100,
      "",
      `M${t}${n}`,
    ].join(","),
  );
  return (
    ["external_id,name,brand,category,price_cents,gtin,mpn", ...rows].join(
      "\n",
    ) + "\n"
  );
}

async function importProducts(
  page: Page,
  t: string,
  category: string,
): Promise<void> {
  await page.goto("/admin/imports");
  await page.getByLabel(/Product file/).setInputFiles({
    name: `prices-${t}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(csv(t, category)),
  });
  await page.getByLabel("Source name").fill(SOURCE);
  await page.getByRole("button", { name: "Check file" }).click();
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page).toHaveURL(/\/admin\/imports\/\d+$/);
  await expect
    .poll(
      async () => {
        await page.reload();
        return page.getByText("Succeeded").first().isVisible();
      },
      { timeout: 90_000 },
    )
    .toBe(true);
}

async function pendingFor(who: AdminWho, t: string): Promise<Held[]> {
  const response = await who.request.get(
    `${PRICE_SYNC}/approvals?status=pending&page_size=100`,
  );
  expect(response.status()).toBe(200);
  const body = (await response.json()) as { items: Held[] };
  return body.items.filter((item) => item.product_name.includes(`Price ${t} `));
}

async function productPrice(who: AdminWho, id: number): Promise<number> {
  const response = await who.request.get(`/api/v1/admin/products/${id}`);
  expect(response.status()).toBe(200);
  return ((await response.json()) as { price_cents: number }).price_cents;
}

/** Rows of `price_history` for a product, read with the database's own client (no history API here). */
async function historyRows(productId: number): Promise<string[]> {
  const { stdout } = await run("docker", [
    "compose",
    "exec",
    "-T",
    "postgres",
    "psql",
    "-U",
    "postgres",
    "-d",
    process.env.POSTGRES_DB ?? "eshop",
    "-tA",
    "-c",
    `SELECT old_price_cents || '>' || new_price_cents || ' ' || source || ' ' || simulated FROM price_history WHERE product_id = ${Number(productId)} ORDER BY id`,
  ]);
  return stdout.split("\n").filter((line) => line.trim() !== "");
}

/** Requests a run (one per window on the server) until a held change of this test appears. */
async function runUntilHeld(
  page: Page,
  who: AdminWho,
  t: string,
  count: number,
): Promise<Held[]> {
  await page.goto("/admin/price-sync");
  await expect(
    page.getByRole("heading", { name: "Price sync", level: 1 }),
  ).toBeVisible();
  await expect(page.getByText("Simulated prices").first()).toBeVisible();
  await page.getByRole("button", { name: "Run sync now" }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Run sync" })
    .click();
  let held: Held[] = [];
  await expect
    .poll(
      async () => {
        held = await pendingFor(who, t);
        if (held.length < count) await send(who, "POST", `${PRICE_SYNC}/runs`);
        return held.length >= count;
      },
      { timeout: 150_000, intervals: [3_000] },
    )
    .toBe(true);
  return held;
}

test("a manager runs the sync, approves one held change once and rejects another (AW-04)", async ({
  page,
  api,
}) => {
  test.setTimeout(300_000);
  const t = tag();
  const category = await createCategory(api);
  await importProducts(page, t, category.slug);

  const held = await runUntilHeld(page, api, t, 2);
  await page.reload();
  const runs = page.getByRole("table", {
    name: "Price sync runs, newest first",
  });
  await expect(runs).toBeVisible();
  await expect(
    runs.getByRole("cell", { name: "Manual" }).first(),
  ).toBeVisible();

  const [toApprove, toReject] = held;
  if (!toApprove || !toReject) throw new Error("two held changes expected");
  expect(toApprove.simulated).toBe(true);
  const rowOf = (name: string) =>
    page.getByRole("row").filter({ hasText: name });
  const approveBefore = await productPrice(api, toApprove.product_id);
  const rejectBefore = await productPrice(api, toReject.product_id);
  expect(approveBefore, "a held change does not touch the price").toBe(
    toApprove.old_cents,
  );

  // Approve: confirm in the dialog; the price changes once and one simulated history row exists.
  await page.goto(`/admin/price-sync?status=pending`);
  await rowOf(toApprove.product_name)
    .getByRole("button", { name: /Approve/ })
    .click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Approve change" })
    .click();
  // While the dialog is open the page behind it is hidden from the accessibility tree.
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await expect(rowOf(toApprove.product_name)).toHaveCount(0);
  expect(await productPrice(api, toApprove.product_id)).toBe(
    toApprove.proposed_cents,
  );
  expect(await historyRows(toApprove.product_id)).toEqual([
    `${toApprove.old_cents}>${toApprove.proposed_cents} simulator true`,
  ]);
  await page.goto("/admin/price-sync?status=approved");
  await expect(rowOf(toApprove.product_name)).toBeVisible();
  await expect(
    rowOf(toApprove.product_name).getByRole("link", {
      name: /Price history of/,
    }),
  ).toHaveAttribute(
    "href",
    `/admin/price-history?product_id=${toApprove.product_id}`,
  );
  // The per-product history page (SHOP-056) shows the change once, labelled simulated.
  await rowOf(toApprove.product_name)
    .getByRole("link", { name: /Price history of/ })
    .click();
  const historyRowsView = page
    .getByRole("table", { name: "Price changes, newest first" })
    .locator("tbody tr");
  await expect(historyRowsView).toHaveCount(1);
  await expect(historyRowsView.first()).toContainText("Simulated");
  await expect(historyRowsView.first()).toContainText("simulator");

  // Reject: the price stays and no history row is written.
  await page.goto(`/admin/price-sync?status=pending`);
  await rowOf(toReject.product_name)
    .getByRole("button", { name: /Reject/ })
    .click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Reject change" })
    .click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await expect(rowOf(toReject.product_name)).toHaveCount(0);
  expect(await productPrice(api, toReject.product_id)).toBe(rejectBefore);
  expect(await historyRows(toReject.product_id)).toEqual([]);
});
