// FR-AUTH-010, AC-019 (SHOP-047 UI, SHOP-078): a back-office account enrolls TOTP two-factor
// authentication on the account page, then signs in with a code. The code is computed here from the
// secret shown on the screen (RFC 6238) at the SERVER's clock; nothing is mocked.
//
// Determinism without waiting for a time step: the server accepts the current step and one either side,
// and rejects a step at or before the last accepted one (replay). So activation uses the current step,
// the first sign-in the next one, and the replay attempt the same code again.
// Needs MFA_ENCRYPTION_KEY in the stack (the CI job and tests/e2e/README.md generate a throwaway one).
import { createAdminAccount } from "../support/admin-account";
import { ANONYMOUS, signInViaApi } from "../support/api";
import { expect, test } from "../support/fixtures";
import { serverStep, totpAtStep } from "../support/totp";

// The setup key and recovery codes are on screen: no picture of them is ever saved.
test.use({ screenshot: "off" });

const CODE_FIELD = "Authentication or recovery code";

test("an administrator enrolls two-factor authentication and then signs in with a code", async ({
  browser,
  baseURL,
  playwright,
}) => {
  const origin = baseURL ?? "";
  const admin = await createAdminAccount();
  const api = await playwright.request.newContext({ baseURL: origin, storageState: ANONYMOUS });
  const context = await browser.newContext({ baseURL: origin });
  const page = await context.newPage();
  await signInViaApi(context.request, origin, admin);

  // Enrollment: password, then the setup key from the screen, then the first code.
  await page.goto("/admin/account");
  await page.getByLabel("Confirm your password to start").fill(admin.password);
  await page.getByRole("button", { name: "Set up two-factor authentication" }).click();
  const keyText = await page.locator("p.font-mono").textContent();
  const secret = (keyText ?? "").replace("Setup key:", "").replace(/\s/g, "");
  expect(secret).toMatch(/^[A-Z2-7]{32}$/);
  const step = await serverStep(api);

  // A code from outside the accepted window is refused and nothing is activated.
  await page.getByLabel("Authentication code").fill(totpAtStep(secret, step + 5));
  await page.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Your recovery codes" })).toHaveCount(0);

  await page.getByLabel("Authentication code").fill(totpAtStep(secret, step));
  await page.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByRole("heading", { name: "Your recovery codes" })).toBeVisible();
  const recovery = (
    await page.getByRole("list", { name: "Recovery codes" }).getByRole("listitem").allTextContents()
  )[0];
  expect(recovery, "a recovery code is shown").toBeTruthy();
  await page.getByRole("button", { name: "I have saved these codes" }).click();
  await expect(
    page.getByText(/Two-factor authentication is on\. Recovery codes left: \d+/),
  ).toBeVisible();

  // Sign-in now needs the second step (fresh browser, no session).
  const signIn = async (code: string) => {
    const fresh = await browser.newContext({ baseURL: origin, storageState: ANONYMOUS });
    const next = await fresh.newPage();
    await next.goto("/sign-in?next=/admin/account");
    await next.getByLabel("Email").fill(admin.email);
    await next.getByLabel("Password", { exact: true }).fill(admin.password);
    await next.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(next.getByLabel(CODE_FIELD)).toBeVisible();
    await next.getByLabel(CODE_FIELD).fill(code);
    await next.getByRole("button", { name: "Verify and sign in" }).click();
    return { fresh, next };
  };

  const wrong = await signIn(totpAtStep(secret, step + 5));
  await expect(wrong.next.locator("[data-error-summary]")).toBeVisible();
  await expect(wrong.next).toHaveURL(/\/sign-in/);
  await wrong.fresh.close();

  const code = totpAtStep(secret, step + 1);
  const ok = await signIn(code);
  await expect(ok.next).toHaveURL(/\/admin\/account/);
  await expect(ok.next.getByRole("heading", { name: "My account" })).toBeVisible();
  await ok.fresh.close();

  const replay = await signIn(code); // the same step again: refused
  await expect(replay.next.locator("[data-error-summary]")).toBeVisible();
  await expect(replay.next).toHaveURL(/\/sign-in/);
  await replay.fresh.close();

  const byRecovery = await signIn(recovery ?? ""); // a recovery code works once
  // The heading, not only the URL: `/sign-in?next=/admin/account` matches the URL pattern too, and
  // closing the page before the code is sent would leave the recovery code unused.
  await expect(byRecovery.next).toHaveURL(/\/admin\/account/);
  await expect(byRecovery.next.getByRole("heading", { name: "My account" })).toBeVisible();
  await byRecovery.fresh.close();
  const reused = await signIn(recovery ?? "");
  await expect(reused.next.locator("[data-error-summary]")).toBeVisible();
  await expect(reused.next).toHaveURL(/\/sign-in/);
  await reused.fresh.close();

  await context.close();
  await api.dispose();
});
