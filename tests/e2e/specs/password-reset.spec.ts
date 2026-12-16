// CW password reset (FR-AUTH-009, SHOP-057): the whole flow through the UI and the Mailpit catcher.
import { uniqueEmail, uniquePassword } from "../support/env";
import { expect, test } from "../support/fixtures";
import { hydrateOnNavigation } from "../support/hydration";
import { mailCount, resetPath, waitForMail } from "../support/mailpit";
import { signInViaApi } from "../support/api";

const GENERIC = "Email or password is incorrect.";

async function requestReset(page: import("@playwright/test").Page, email: string): Promise<string> {
  await page.goto("/forgot-password");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  const status = page.getByRole("status").filter({ hasText: "Check your email" });
  await expect(status).toBeVisible();
  return (await status.innerText()).trim();
}

async function submitNewPassword(page: import("@playwright/test").Page, password: string) {
  await page.getByLabel("New password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Set new password" }).click();
}

test("a customer resets a forgotten password and every old session ends", async ({
  page,
  browser,
  customer,
  baseURL,
  request,
}) => {
  // An existing session on another device (a second browser context).
  const other = await browser.newContext({ baseURL });
  await signInViaApi(other.request, baseURL ?? "", customer);
  const otherPage = hydrateOnNavigation(await other.newPage());
  await otherPage.goto("/account");
  await expect(otherPage).toHaveURL(/\/account$/);

  // The generic confirmation is the same for a known and an unknown address.
  const known = await requestReset(page, customer.email);
  const unknownEmail = uniqueEmail("e2e-unknown");
  const unknown = await requestReset(page, unknownEmail);
  expect(known).toBe(unknown);
  expect(known).not.toContain(customer.email);

  // The reset email reaches the catcher; the unknown address gets none.
  const text = await waitForMail(request, customer.email, "Reset your eShop password");
  expect(await mailCount(request, unknownEmail)).toBe(0);
  const link = resetPath(text);

  // The token is in the fragment and leaves the address bar once the page has read it.
  await page.goto(link);
  await expect(page.getByLabel("New password", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/reset-password$/);
  expect(page.url()).not.toContain("token");

  const next = uniquePassword();
  await submitNewPassword(page, next);
  await expect(page.getByRole("status").filter({ hasText: "Password changed" })).toBeVisible();

  // The old password no longer works; the new one does.
  await page.goto("/sign-in");
  await page.getByLabel("Email", { exact: true }).fill(customer.email);
  await page.getByLabel("Password", { exact: true }).fill(customer.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(GENERIC)).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(next);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/account$/);

  // The session of the other device is signed out on its very next request.
  const session = await other.request.get("/api/v1/auth/session");
  expect(((await session.json()) as { authenticated: boolean }).authenticated).toBe(false);
  await otherPage.goto("/account");
  await expect(otherPage).toHaveURL(/\/sign-in/);
  await other.close();

  // The link works once.
  await page.context().clearCookies();
  await page.goto(link);
  await submitNewPassword(page, uniquePassword());
  await expect(page.getByText(/This reset link is invalid or has expired/).first()).toBeVisible();
  await page.goto("/sign-in");
  await page.getByLabel("Email", { exact: true }).fill(customer.email);
  await page.getByLabel("Password", { exact: true }).fill(next);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/account$/); // the replay changed nothing
});

test("a reset link without a token, or with a malformed one, is refused", async ({ page }) => {
  await page.goto("/reset-password");
  await expect(page.getByText("This reset link is invalid or has expired.")).toBeVisible();
  await page.goto("/reset-password#token=short");
  await expect(page.getByText("This reset link is invalid or has expired.")).toBeVisible();
});

test("a weak new password is rejected before the link is used up", async ({
  page,
  customer,
  request,
}) => {
  await requestReset(page, customer.email);
  const link = resetPath(
    await waitForMail(request, customer.email, "Reset your eShop password"),
  );
  await page.goto(link);
  await submitNewPassword(page, "short");
  await expect(page.getByText("Use at least 12 characters.")).toBeVisible();
  await submitNewPassword(page, uniquePassword()); // the same link still works
  await expect(page.getByRole("status").filter({ hasText: "Password changed" })).toBeVisible();
});
