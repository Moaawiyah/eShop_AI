// AW-07: audit investigation. AC-020: one audit entry per back-office write, with no secrets.
import {
  adjustStock,
  auditEvents,
  createCategory,
  createProduct,
  retire,
  tag,
  type OwnCategory,
  type OwnProduct,
} from "../support/admin-data";
import { ANONYMOUS, registerViaApi } from "../support/api";
import { expect, test } from "../support/admin-fixtures";
import { apiShopper, orderViaApi } from "../support/commerce";
import { newCustomer } from "../support/env";
import { confirmIdentityIfAsked } from "../support/reauth";

const day = (offset: number): string =>
  new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);

test.describe("audit", () => {
  let category: OwnCategory;
  let product: OwnProduct;

  test.beforeEach(async ({ api }) => {
    category = await createCategory(api);
    product = await createProduct(api, category.id, { activate: true });
  });
  test.afterEach(async ({ api }) => {
    await retire(api, product, category);
  });

  test("an investigator filters by actor and time, reads before and after, and keeps the URL (AW-07)", async ({
    page,
    api,
    admin,
  }) => {
    await adjustStock(api, product.id, 12, "received");
    await adjustStock(api, product.id, -2, "damaged");

    await page.goto("/admin/audit");
    await expect(page.getByRole("heading", { name: "Audit", level: 1 })).toBeVisible();
    await page.getByLabel("Actor ID").fill(String(admin.id));
    await page.getByLabel("Action").fill("inventory.adjust");
    await page.getByLabel("Target ID").fill(String(product.id));
    await page.getByLabel("From (UTC date)").fill(day(-1));
    await page.getByLabel("To (UTC date)").fill(day(1));
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page).toHaveURL(/actor_id=\d+/);

    const rows = page.getByRole("table", { name: /Audit events/ }).locator("tbody tr");
    await expect(rows).toHaveCount(2);
    for (const row of await rows.all()) {
      await expect(row).toContainText("inventory.adjust");
      await expect(row).toContainText(admin.account.email);
    }

    // Before and after values of the newest change (the -2 adjustment: 12 -> 10).
    await rows.first().getByText("Changes").click();
    const details = rows.first().locator("details");
    await expect(details).toContainText("Before:");
    await expect(details).toContainText("After:");
    await expect(details.locator("dd").filter({ hasText: "Before: 12" })).toHaveCount(1);
    await expect(details.locator("dd").filter({ hasText: "After: 10" })).toHaveCount(1);

    // Filters survive a reload (they live in the URL and fill the form again).
    const url = page.url();
    await page.reload();
    expect(page.url()).toBe(url);
    await expect(page.getByLabel("Actor ID")).toHaveValue(String(admin.id));
    await expect(page.getByLabel("Action")).toHaveValue("inventory.adjust");
    await expect(page.getByLabel("From (UTC date)")).toHaveValue(day(-1));
    await expect(rows).toHaveCount(2);

    // The creation of the product is found by actor and target; a future range finds nothing.
    await page.goto(
      `/admin/audit?actor_id=${admin.id}&target_type=product&target_id=${product.id}&action=product.create`,
    );
    await expect(rows).toHaveCount(1);
    await page.goto(`/admin/audit?actor_id=${admin.id}&from=${day(1)}&to=${day(2)}`);
    await expect(page.getByText("No audit events found")).toBeVisible();
  });

  test("each UI write adds exactly one audit entry and no secret (AC-020)", async ({
    page,
    api,
    admin,
    playwright,
    baseURL,
    catalog,
  }) => {
    const base = baseURL ?? "";
    const count = async () => (await auditEvents(api, { actor_id: admin.id })).total;
    const secrets: string[] = [admin.account.password];
    const expectOneEntry = async (
      before: number,
      expected: { action: string; target_type: string; target_id: string },
    ) => {
      await expect.poll(count).toBe(before + 1);
      const { items } = await auditEvents(api, { actor_id: admin.id, action: expected.action });
      const event = items.find((e) => e.target_id === expected.target_id);
      expect(event, `${expected.action} for ${expected.target_id}`).toBeDefined();
      expect(event?.target_type).toBe(expected.target_type);
      expect(event?.actor?.id).toBe(admin.id);
      expect(Date.now() - Date.parse(event?.occurred_at ?? "")).toBeLessThan(120_000);
      return count();
    };

    // 1. Product create (form).
    let before = await count();
    const t = tag();
    await page.goto("/admin/products/new");
    await page.getByLabel("SKU").fill(`E2E-AUD-${t.toUpperCase()}`);
    await page.getByLabel("Slug").fill(`e2e-aud-${t}`);
    await page.getByLabel("Name", { exact: true }).fill(`E2E Audited ${t}`);
    await page.getByLabel("Brand").fill("E2E Brand");
    await page.getByLabel("Category").selectOption(String(category.id));
    await page.getByLabel("Price", { exact: true }).fill("19.99");
    await page.getByRole("button", { name: "Create draft product" }).click();
    await expect(page).toHaveURL(/\/admin\/products\/\d+$/);
    const created = new URL(page.url()).pathname.split("/").pop() ?? "";
    before = await expectOneEntry(before, {
      action: "product.create",
      target_type: "product",
      target_id: created,
    });

    // 2. Stock adjustment (dialog).
    await page.goto(`/admin/inventory?q=${product.sku}&status=all`);
    await page.getByRole("button", { name: /Adjust/ }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByLabel("Change (units)").fill("7");
    await dialog.getByLabel("Reason (required)").selectOption("received");
    await dialog.getByRole("button", { name: "Save adjustment" }).click();
    await expect(dialog).toBeHidden();
    before = await expectOneEntry(before, {
      action: "inventory.adjust",
      target_type: "inventory_item",
      target_id: String(product.id),
    });

    // 3. Order transition (dialog).
    const [item] = catalog.buyable;
    if (!item) throw new Error("no buyable product");
    const shopper = await apiShopper(playwright, base);
    secrets.push(shopper.customer.password);
    const number = await orderViaApi(shopper, item.product_id, 1);
    before = await count();
    await page.goto(`/admin/orders/${number}`);
    await page.getByRole("button", { name: "Mark as processing", exact: true }).click();
    await dialog.getByRole("button", { name: "Mark as processing", exact: true }).click();
    await expect(dialog).toBeHidden();
    before = await expectOneEntry(before, {
      action: "order.transition",
      target_type: "order",
      target_id: number,
    });

    // 4. Role grant (roles page).
    const grantee = newCustomer();
    secrets.push(grantee.password);
    const anonymous = await playwright.request.newContext({ baseURL: base, storageState: ANONYMOUS });
    await registerViaApi(anonymous, base, grantee);
    await anonymous.dispose();
    before = await count();
    await page.goto("/admin/roles");
    await page.getByLabel("User email (exact match)").fill(grantee.email);
    await page.getByRole("button", { name: "Look up" }).click();
    await page.getByRole("button", { name: /^Grant Administrator/ }).click();
    const granted = page.getByText(`${grantee.name} now holds the Administrator role.`);
    await confirmIdentityIfAsked(page, admin.account.password, () => granted.isVisible());
    await expect(granted).toBeVisible();
    const found = (await (
      await api.request.get(`/api/v1/admin/users/by-email?email=${encodeURIComponent(grantee.email)}`)
    ).json()) as { id: number };
    await expectOneEntry(before, {
      action: "role.grant",
      target_type: "user",
      target_id: String(found.id),
    });

    // No secret value or secret-looking field in the API response or on the audit page.
    const everything = await auditEvents(api, { actor_id: admin.id });
    const csrf = ((await (await api.request.get("/api/v1/auth/csrf")).json()) as { csrf_token: string })
      .csrf_token;
    const session = (await page.context().cookies()).find((c) => /session/i.test(c.name))?.value ?? "";
    for (const secret of [...secrets, csrf, session]) {
      expect(secret.length).toBeGreaterThan(8);
      expect(everything.raw).not.toContain(secret);
    }
    for (const event of everything.items) {
      expect(Object.keys(event.changes).join(" ")).not.toMatch(/passw|token|secret|csrf|cookie/i);
    }
    await page.goto(`/admin/audit?actor_id=${admin.id}`);
    const text = await page.locator("main").innerText();
    for (const secret of [...secrets, csrf, session]) expect(text).not.toContain(secret);
  });
});
