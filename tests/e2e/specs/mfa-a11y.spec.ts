// AC-032, NFR-ACC-001 (SHOP-078): axe scans (WCAG 2.2 A/AA, serious and critical fail) in light and dark
// theme for the back-office account page and every two-factor screen: the password step, the setup key
// and code step, the recovery codes, the enabled state and the sign-in challenge. The flow is the one of
// `admin-mfa.spec.ts` (TOTP computed from the secret shown on screen, at the server's clock); nothing is
// mocked. Needs MFA_ENCRYPTION_KEY in the stack, like that spec.
import { createAdminAccount } from "../support/admin-account";
import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import { ANONYMOUS, signInViaApi } from "../support/api";
import { expect, test } from "../support/fixtures";
import { serverStep, totpAtStep } from "../support/totp";

// The setup key and recovery codes are on screen: no picture of them is ever saved.
test.use({ screenshot: "off" });

const THEMES: Theme[] = ["light", "dark"];

for (const theme of THEMES) {
  test(`account page and two-factor screens (${theme} theme) have no serious or critical violations`, async ({
    browser,
    baseURL,
    playwright,
  }) => {
    const origin = baseURL ?? "";
    const admin = await createAdminAccount();
    const api = await playwright.request.newContext({ baseURL: origin, storageState: ANONYMOUS });
    const context = await browser.newContext({ baseURL: origin });
    const page = await context.newPage();
    await useTheme(page, theme);
    await signInViaApi(context.request, origin, admin);
    const scan = async (target: typeof page) => {
      await expect(target.locator("html")).toHaveClass(theme === "dark" ? /dark/ : /^(?!.*dark)/);
      await expectNoSeriousViolations(target);
    };

    // The account page before enrollment (also the password step of the enrollment).
    await page.goto("/admin/account");
    await expect(page.getByRole("heading", { name: "My account" })).toBeVisible();
    await expect(page.getByLabel("Confirm your password to start")).toBeVisible();
    await scan(page);

    // Setup key and code entry.
    await page.getByLabel("Confirm your password to start").fill(admin.password);
    await page.getByRole("button", { name: "Set up two-factor authentication" }).click();
    const keyText = await page.locator("p.font-mono").textContent();
    const secret = (keyText ?? "").replace("Setup key:", "").replace(/\s/g, "");
    expect(secret).toMatch(/^[A-Z2-7]{32}$/);
    await scan(page);

    // The refused-code error state, then the recovery codes.
    const step = await serverStep(api);
    await page.getByLabel("Authentication code").fill(totpAtStep(secret, step + 5));
    await page.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toBeVisible();
    await scan(page);
    await page.getByLabel("Authentication code").fill(totpAtStep(secret, step));
    await page.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByRole("heading", { name: "Your recovery codes" })).toBeVisible();
    await scan(page);

    // Two-factor authentication is on.
    await page.getByRole("button", { name: "I have saved these codes" }).click();
    await expect(
      page.getByText(/Two-factor authentication is on\. Recovery codes left: \d+/),
    ).toBeVisible();
    await scan(page);

    // The sign-in challenge (fresh browser, no session), plain and with a refused code.
    const fresh = await browser.newContext({ baseURL: origin, storageState: ANONYMOUS });
    const next = await fresh.newPage();
    await useTheme(next, theme);
    await next.goto("/sign-in?next=/admin/account");
    await next.getByLabel("Email").fill(admin.email);
    await next.getByLabel("Password", { exact: true }).fill(admin.password);
    await next.getByRole("button", { name: "Sign in", exact: true }).click();
    const code = next.getByLabel("Authentication or recovery code");
    await expect(code).toBeVisible();
    await scan(next);
    await code.fill(totpAtStep(secret, step + 5));
    await next.getByRole("button", { name: "Verify and sign in" }).click();
    await expect(next.locator("[data-error-summary]")).toBeVisible();
    await scan(next);

    await fresh.close();
    await context.close();
    await api.dispose();
  });
}
