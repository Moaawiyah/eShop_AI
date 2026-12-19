// FR-ADM-002, FR-ADM-009 (roles and accounts): role grant and revocation, account disabling and re-enabling.
import type { Page } from "@playwright/test";

import { customerPage, expect, test } from "../support/admin-fixtures";
import { ANONYMOUS, registerViaApi, signInViaApi } from "../support/api";
import { newCustomer } from "../support/env";
import { confirmIdentityIfAsked } from "../support/reauth";

const STAFF_PAGE_SIZE = 20;

/** The roles page that lists the user (staff are ordered by ID, so new grants come last). */
async function openStaffRow(page: Page, email: string) {
  const first = await page.request.get(`/api/v1/admin/users?page_size=${STAFF_PAGE_SIZE}`);
  const pages = ((await first.json()) as { pagination: { total_pages: number } }).pagination
    .total_pages;
  await page.goto(`/admin/roles?page=${pages}`);
  return page.getByRole("row").filter({ hasText: email });
}

test("an administrator grants and revokes the administrator role (role assignment)", async ({
  page,
  admin: administrator,
  browser,
  playwright,
  baseURL,
}) => {
  const base = baseURL ?? "";
  const user = newCustomer();
  const anonymous = await playwright.request.newContext({ baseURL: base, storageState: ANONYMOUS });
  await registerViaApi(anonymous, base, user);
  await anonymous.dispose();

  // The user is a customer: signed in, the back office is refused.
  const before = await customerPage(browser, base, user);
  const stale = before.context().request;
  await before.goto("/admin");
  await expect(before.getByRole("heading", { name: "Not authorized" })).toBeVisible();
  expect((await stale.get("/api/v1/admin/products")).status()).toBe(403);

  // Grant through the roles page.
  await page.goto("/admin/roles");
  await expect(page.getByRole("heading", { name: "Roles", level: 1 })).toBeVisible();
  await page.getByLabel("User email (exact match)").fill(user.email);
  await page.getByRole("button", { name: "Look up" }).click();
  await page.getByRole("button", { name: /^Grant Administrator/ }).click();
  const granted = page.getByText(`${user.name} now holds the Administrator role.`);
  await confirmIdentityIfAsked(page, administrator.account.password, () => granted.isVisible());
  await expect(granted).toBeVisible();

  // The grant revoked the old session; signing in again gives a staff session that reaches /admin.
  const old = await stale.get("/api/v1/auth/session");
  expect(((await old.json()) as { authenticated: boolean }).authenticated).toBe(false);
  await before.context().close();
  const promoted = await customerPage(browser, base, user);
  await promoted.goto("/admin");
  await expect(promoted.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
  const admin = promoted.context().request;
  expect((await admin.get("/api/v1/admin/products")).status()).toBe(200);

  // Revoke through the roles page: the user's next admin request is refused.
  const row = await openStaffRow(page, user.email);
  await row.getByRole("button", { name: /Revoke Administrator/ }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Revoke role" }).click();
  const dialogs = page.getByRole("alertdialog");
  const closed = async () => (await dialogs.count()) === 0;
  await confirmIdentityIfAsked(page, administrator.account.password, closed);
  await expect(dialogs).toBeHidden();
  await expect(await openStaffRow(page, user.email)).toHaveCount(0);
  expect([401, 403]).toContain((await admin.get("/api/v1/admin/products")).status());
  await promoted.goto("/admin");
  await expect(promoted).toHaveURL(/\/sign-in/);
  await promoted.context().close();

  // The role is gone: signing in again gives a customer session that cannot use the back office.
  const again = await customerPage(browser, base, user);
  await again.goto("/admin");
  await expect(again.getByRole("heading", { name: "Not authorized" })).toBeVisible();
  await again.context().close();
});

test("disabling a customer ends the session and blocks sign-in until re-enabled", async ({
  page,
  admin,
  browser,
  playwright,
  baseURL,
}) => {
  const base = baseURL ?? "";
  const user = newCustomer();
  const anonymous = await playwright.request.newContext({ baseURL: base, storageState: ANONYMOUS });
  await registerViaApi(anonymous, base, user);
  await anonymous.dispose();
  const shop = await customerPage(browser, base, user);
  await shop.goto("/account");
  await expect(shop.getByRole("heading", { name: "Your account" })).toBeVisible();

  // Find the customer by exact email and disable the account.
  await page.goto("/admin/customers");
  await page.getByLabel("Exact email address").fill(user.email);
  await page.getByRole("button", { name: "Apply filters" }).click();
  const found = page.getByRole("table", { name: /Customers/ }).getByRole("link");
  await expect(found).toHaveCount(1);
  await found.click();
  await expect(page.getByRole("heading", { name: user.name, level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Disable account" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Disable account" }).click();
  const enable = page.getByRole("button", { name: "Enable account" });
  await confirmIdentityIfAsked(page, admin.account.password, () => enable.isVisible());
  await expect(enable).toBeVisible();

  // The existing session is rejected on the next request.
  expect((await shop.context().request.get("/api/v1/orders")).status()).toBe(401);
  await shop.goto("/account");
  await expect(shop).toHaveURL(/\/sign-in/);

  // Sign-in fails with the generic error (no hint that the account is disabled).
  await shop.getByLabel("Email").fill(user.email);
  await shop.getByLabel("Password", { exact: true }).fill(user.password);
  await shop.getByRole("button", { name: "Sign in" }).click();
  await expect(shop.getByText("Email or password is incorrect.")).toBeVisible();
  await expect(shop.getByText(/disabled|inactive|suspended/i)).toHaveCount(0);
  await shop.context().close();

  // Re-enabling restores sign-in.
  await page.getByRole("button", { name: "Enable account" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Enable account" }).click();
  await expect(page.getByRole("button", { name: "Disable account" })).toBeVisible();
  const back = await playwright.request.newContext({ baseURL: base, storageState: ANONYMOUS });
  await signInViaApi(back, base, user);
  expect((await back.get("/api/v1/orders")).status()).toBe(200);
  await back.dispose();
});
