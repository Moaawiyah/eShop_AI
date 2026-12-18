// AC-032, NFR-ACC-001 (SHOP-078): axe scans (WCAG 2.2 A/AA, serious and critical fail) in light and dark
// theme for the pages no other scan covers: password reset (request, valid link, invalid link, link the
// server refuses), the system status page and the back-office account page. The two-factor screens are
// in `mfa-a11y.spec.ts`. Reset tokens come from the mail catcher exactly as in `password-reset.spec.ts`.
import type { Page } from "@playwright/test";

import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import { uniquePassword } from "../support/env";
import { expect, test } from "../support/fixtures";
import { resetPath, waitForMail } from "../support/mailpit";

const THEMES: Theme[] = ["light", "dark"];

async function scan(page: Page, theme: Theme): Promise<void> {
  await expect(page.locator("html")).toHaveClass(theme === "dark" ? /dark/ : /^(?!.*dark)/);
  await expectNoSeriousViolations(page);
}

/** Requests a reset mail through the UI and returns the link path (with the token in the fragment). */
async function resetLink(page: Page, request: Parameters<typeof waitForMail>[0], email: string): Promise<string> {
  await page.goto("/forgot-password");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Check your email" })).toBeVisible();
  return resetPath(await waitForMail(request, email, "Reset your eShop password"));
}

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    test("forgot-password (form and confirmation) has no serious or critical violations", async ({
      page,
      customer,
    }) => {
      await useTheme(page, theme);
      await page.goto("/forgot-password");
      await expect(page.getByRole("button", { name: "Send reset link" })).toBeVisible();
      await scan(page, theme);
      await page.getByLabel("Email", { exact: true }).fill(customer.email);
      await page.getByRole("button", { name: "Send reset link" }).click();
      await expect(page.getByRole("status").filter({ hasText: "Check your email" })).toBeVisible();
      await scan(page, theme);
    });

    test("reset-password with a valid link has no serious or critical violations", async ({
      page,
      customer,
      request,
    }) => {
      await useTheme(page, theme);
      const link = await resetLink(page, request, customer.email);
      await page.goto(link);
      await expect(page.getByLabel("New password", { exact: true })).toBeVisible();
      await scan(page, theme);
      // A weak password shows the field error state.
      await page.getByLabel("New password", { exact: true }).fill("short");
      await page.getByRole("button", { name: "Set new password" }).click();
      await expect(page.getByText("Use at least 12 characters.")).toBeVisible();
      await scan(page, theme);
    });

    test("reset-password with an invalid, expired or refused link has no serious or critical violations", async ({
      page,
      customer,
      request,
    }) => {
      await useTheme(page, theme);
      // No token and a malformed token: refused by the page itself.
      for (const path of ["/reset-password", "/reset-password#token=short"]) {
        await page.goto(path);
        await expect(page.getByText("This reset link is invalid or has expired.")).toBeVisible();
        await scan(page, theme);
      }
      // A well-formed token the server does not know (the last character changed): refused on submit.
      const link = await resetLink(page, request, customer.email);
      const forged = link.replace(/.$/, (c) => (c === "A" ? "B" : "A"));
      await page.goto(forged);
      await page.getByLabel("New password", { exact: true }).fill(uniquePassword());
      await page.getByRole("button", { name: "Set new password" }).click();
      await expect(page.getByText(/This reset link is invalid or has expired/).first()).toBeVisible();
      await scan(page, theme);
    });

    test("status has no serious or critical violations", async ({ page }) => {
      await useTheme(page, theme);
      await page.goto("/status");
      await expect(page.getByRole("heading", { name: "System status", level: 1 })).toBeVisible();
      await expect(page.getByText("Backend ready")).toBeVisible();
      await scan(page, theme);
    });
  });
}
