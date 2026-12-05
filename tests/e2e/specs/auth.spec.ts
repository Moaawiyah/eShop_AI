// CW-01, AC-004: registration, sign-in, sign-out, generic errors, safe redirects.
import { newCustomer } from "../support/env";
import { expect, test } from "../support/fixtures";

async function submitSignIn(
  page: import("@playwright/test").Page,
  email: string,
  password: string,
) {
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test.describe("registration", () => {
  test("shows a neutral confirmation, and the same one for an existing email", async ({
    page,
  }) => {
    const customer = newCustomer();
    const confirmations: string[] = [];
    for (let attempt = 0; attempt < 2; attempt += 1) {
      await page.goto("/register");
      await page.getByLabel("Name", { exact: true }).fill(customer.name);
      await page.getByLabel("Email", { exact: true }).fill(customer.email);
      await page.getByLabel("Password", { exact: true }).fill(customer.password);
      await page.getByRole("button", { name: "Create account" }).click();
      const status = page.getByRole("status").filter({ hasText: "Registration received" });
      await expect(status).toBeVisible();
      confirmations.push((await status.innerText()).trim());
    }
    expect(confirmations[0]).toBe(confirmations[1]);
    expect(confirmations[0]).not.toMatch(/already|exists|taken/i);
  });

  test("rejects a too-short password with a field message", async ({ page }) => {
    const customer = newCustomer();
    await page.goto("/register");
    await page.getByLabel("Name", { exact: true }).fill(customer.name);
    await page.getByLabel("Email", { exact: true }).fill(customer.email);
    await page.getByLabel("Password", { exact: true }).fill("short");
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.getByText("Use at least 12 characters.")).toBeVisible();
  });
});

// Budget: failed sign-ins count towards a per-address limit of 5 a minute that
// all specs share, so keep failures to the two in the wrong-password test.
test.describe("sign-in and sign-out", () => {
  test("signs in, shows the display name, signs out", async ({ page, customer }) => {
    await page.goto("/sign-in");
    await submitSignIn(page, customer.email, customer.password);
    await expect(page).toHaveURL(/\/account$/);
    const menu = page.getByRole("button", { name: `Account menu for ${customer.name}` });
    await expect(menu).toBeVisible();
    await expect(page.getByText(customer.email)).toBeVisible();

    await menu.click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("link", { name: /sign in/i }).first()).toBeVisible();
    await expect(menu).toHaveCount(0);
  });

  test("a wrong password gives the same generic error as an unknown account", async ({
    page,
    customer,
  }) => {
    const generic = "Email or password is incorrect.";
    await page.goto("/sign-in");
    await submitSignIn(page, customer.email, "definitely-the-wrong-password");
    await expect(page.getByText(generic)).toBeVisible();
    await expect(page).toHaveURL(/\/sign-in/);

    await page.goto("/sign-in");
    await submitSignIn(page, newCustomer().email, "definitely-the-wrong-password");
    await expect(page.getByText(generic)).toBeVisible();
  });

  test("honours a safe next path", async ({ page, customer }) => {
    await page.goto("/sign-in?next=/search%3Fq%3Dheadphones");
    await submitSignIn(page, customer.email, customer.password);
    await expect(page).toHaveURL(/\/search\?q=headphones$/);
  });

  for (const unsafe of ["//evil.example", "https://evil.example/x", "/\\evil.example"]) {
    test(`ignores the unsafe next ${unsafe}`, async ({ page, customer }) => {
      await page.goto(`/sign-in?next=${encodeURIComponent(unsafe)}`);
      await submitSignIn(page, customer.email, customer.password);
      await expect(page).toHaveURL(/\/account$/);
      expect(new URL(page.url()).hostname).not.toContain("evil");
    });
  }
});
