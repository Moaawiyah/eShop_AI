// Session handling: protected route, cookie attributes, password change, expiry.
import { signInViaApi } from "../support/api";
import { uniquePassword } from "../support/env";
import { expect, test } from "../support/fixtures";
import { hydrateOnNavigation } from "../support/hydration";

test("/account redirects to sign-in with next while signed out", async ({ page }) => {
  await page.goto("/account");
  await expect(page).toHaveURL(/\/sign-in\?next=(%2F|\/)account$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("the session cookie is HttpOnly, SameSite=Lax and site-wide", async ({
  signedInPage,
  context,
  baseURL,
}) => {
  await signedInPage.goto("/account");
  const cookies = await context.cookies(baseURL);
  const session = cookies.find((c) => /session/i.test(c.name));
  expect(session, "session cookie").toBeDefined();
  expect(session?.httpOnly).toBe(true);
  expect(session?.sameSite).toBe("Lax");
  expect(session?.path).toBe("/");
  // `Secure` is required outside local HTTP development (SESSION_COOKIE_SECURE).
  expect(session?.secure).toBe(new URL(baseURL ?? "").protocol === "https:");
});

test("changing the password signs out the other session", async ({
  signedInPage,
  browser,
  customer,
  baseURL,
}) => {
  const other = await browser.newContext({ baseURL });
  await signInViaApi(other.request, baseURL ?? "", customer);
  const otherPage = hydrateOnNavigation(await other.newPage());
  await otherPage.goto("/account");
  await expect(otherPage).toHaveURL(/\/account$/);

  const next = uniquePassword();
  await signedInPage.goto("/account");
  await signedInPage.getByLabel("Current password").fill(customer.password);
  await signedInPage.getByLabel("New password", { exact: true }).fill(next);
  await signedInPage.getByRole("button", { name: "Change password" }).click();
  await expect(signedInPage.getByText(/Your password was changed/)).toBeVisible();

  await otherPage.goto("/account");
  await expect(otherPage).toHaveURL(/\/sign-in/);
  await other.close();

  // The current session survives the change (a fresh one is issued).
  await signedInPage.goto("/account");
  await expect(signedInPage).toHaveURL(/\/account$/);
});

test("a deleted session cookie is treated as signed out", async ({ signedInPage, context }) => {
  await signedInPage.goto("/account");
  await expect(signedInPage).toHaveURL(/\/account$/);
  await context.clearCookies();
  await signedInPage.goto("/account");
  await expect(signedInPage).toHaveURL(/\/sign-in\?next=/);
});

test("a tampered session cookie is treated as signed out", async ({ signedInPage, context, baseURL }) => {
  await signedInPage.goto("/account");
  const cookies = await context.cookies(baseURL);
  const session = cookies.find((c) => /session/i.test(c.name));
  expect(session).toBeDefined();
  await context.clearCookies();
  await context.addCookies([{ ...session!, value: "x".repeat(43) }]);
  await signedInPage.goto("/account");
  await expect(signedInPage).toHaveURL(/\/sign-in\?next=/);
  await signedInPage.goto("/");
  await expect(signedInPage.getByRole("link", { name: /sign in/i }).first()).toBeVisible();
});
