// AW-06: order processing from paid to delivered, as the customer sees it.
import type { Page } from "@playwright/test";

import { customerPage, expect, send, test } from "../support/admin-fixtures";
import { apiShopper, orderViaApi } from "../support/commerce";

async function transition(page: Page, button: string, confirm: string, note?: string) {
  await page.getByRole("button", { name: button, exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  if (note) await dialog.getByLabel(/Note/).fill(note);
  await dialog.getByRole("button", { name: confirm, exact: true }).click();
  await expect(dialog).toBeHidden();
}

test("an administrator moves a paid order to delivered and the customer sees it (AW-06)", async ({
  page,
  api,
  browser,
  playwright,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const shopper = await apiShopper(playwright, baseURL ?? "");
  const number = await orderViaApi(shopper, item.product_id, 1);

  // Filter the paid orders and open the order.
  await page.goto("/admin/orders");
  await expect(page.getByRole("heading", { name: "Orders", level: 1 })).toBeVisible();
  await page.getByLabel(/^Order number/).fill(number);
  await page.getByLabel("Status", { exact: true }).selectOption("paid");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page).toHaveURL(/status=paid/);
  const row = page.getByRole("table", { name: /Orders/ }).getByRole("row", { name: new RegExp(number) });
  await expect(row).toContainText("Paid");
  await row.getByRole("link", { name: number }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(number);

  // Only the valid next steps are offered (paid: processing or cancel).
  const actions = page.getByRole("group", { name: "Order actions" });
  await expect(actions.getByRole("button", { name: "Mark as processing" })).toBeVisible();
  await expect(actions.getByRole("button", { name: "Mark as shipped" })).toHaveCount(0);
  await expect(actions.getByRole("button", { name: "Mark as delivered" })).toHaveCount(0);

  await transition(page, "Mark as processing", "Mark as processing");
  await expect(actions.getByRole("button", { name: "Mark as shipped" })).toBeVisible();
  await expect(actions.getByRole("button", { name: "Mark as processing" })).toHaveCount(0);
  await expect(actions.getByRole("button", { name: "Mark as delivered" })).toHaveCount(0);

  await transition(page, "Mark as shipped", "Mark as shipped", "Left the e2e warehouse");
  await expect(actions.getByRole("button", { name: "Mark as delivered" })).toBeVisible();
  await expect(actions.getByRole("button", { name: "Mark as shipped" })).toHaveCount(0);
  await expect(page.getByText("Tracking number:")).toBeVisible();

  // The customer sees the new status and the tracking number while the order is shipped.
  const shop = await customerPage(browser, baseURL ?? "", shopper.customer);
  await shop.goto(`/account/orders/${number}`);
  const tracking = shop.getByRole("region", { name: "Tracking" });
  await expect(tracking).toContainText("Tracking number:");
  await expect(tracking).toContainText("Left the e2e warehouse");
  await expect(shop.getByText("Shipped", { exact: true }).first()).toBeVisible();

  await transition(page, "Mark as delivered", "Mark as delivered");
  await expect(page.getByText("No status changes are available for this order.")).toBeVisible();
  await expect(actions).toHaveCount(0);

  await shop.reload();
  await expect(shop.getByText("Delivered", { exact: true }).first()).toBeVisible();
  await expect(shop.getByRole("region", { name: "Tracking" })).toContainText("Tracking number:");
  await shop.context().close();

  // An invalid transition is refused by the server as well (delivered is final).
  const refused = await send(api, "POST", `/api/v1/admin/orders/${number}/transitions`, {
    status: "processing",
  });
  expect(refused.status()).toBe(409);
});
