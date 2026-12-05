// AC-032, NFR-ACC-001: axe scans (WCAG 2.2 A/AA) in light and dark theme.
import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import { expect, test } from "../support/fixtures";
import type { CatalogFacts } from "../support/catalog";

const THEMES: Theme[] = ["light", "dark"];

type PageDef = { name: string; path: (c: CatalogFacts) => string; ready: RegExp | string };

const PUBLIC_PAGES: PageDef[] = [
  { name: "home", path: () => "/", ready: "eShop_AI" },
  { name: "category", path: (c) => `/c/${c.category.slug}`, ready: "products" },
  { name: "search", path: (c) => `/search?q=${encodeURIComponent(c.search.term)}`, ready: "product" },
  { name: "product", path: (c) => `/p/${c.product.slug}`, ready: "Specifications" },
  {
    name: "compare",
    path: (c) => `/compare?products=${c.compare.map((p) => p.slug).join(",")}`,
    ready: "Highlight differences",
  },
  { name: "sign-in", path: () => "/sign-in", ready: "Welcome back" },
  { name: "register", path: () => "/register", ready: "Create account" },
];

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    for (const def of PUBLIC_PAGES) {
      test(`${def.name} has no serious or critical violations`, async ({ page, catalog }) => {
        await useTheme(page, theme);
        await page.goto(def.path(catalog));
        await expect(page.getByText(def.ready).first()).toBeVisible();
        await expect(page.locator("html")).toHaveClass(theme === "dark" ? /dark/ : /^(?!.*dark)/);
        await expectNoSeriousViolations(page);
      });
    }

    test("account (signed in) has no serious or critical violations", async ({
      signedInPage,
    }) => {
      await useTheme(signedInPage, theme);
      await signedInPage.goto("/account");
      await expect(signedInPage.getByRole("heading", { name: "Your account" })).toBeVisible();
      await expectNoSeriousViolations(signedInPage);
    });
  });
}

test.describe("keyboard", () => {
  test("the skip link is the first stop, visible, and moves focus to the content", async ({
    page,
  }) => {
    await page.goto("/");
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeInViewport();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#main-content$/);
  });

  test("main navigation controls show a visible focus indicator", async ({ page }) => {
    await page.goto("/");
    const search = page.getByRole("searchbox", { name: "Search products" });
    await search.focus();
    const ring = await search.evaluate((el) => {
      const s = getComputedStyle(el);
      return `${s.outlineStyle}|${s.outlineWidth}|${s.boxShadow}|${s.borderColor}`;
    });
    expect(ring).not.toMatch(/^none\|0px\|none\|/);
    const theme = page.getByRole("button", { name: "Change theme" });
    await theme.focus();
    const shadow = await theme.evaluate((el) => getComputedStyle(el).boxShadow);
    const outline = await theme.evaluate((el) => getComputedStyle(el).outlineStyle);
    expect(shadow !== "none" || outline !== "none").toBe(true);
  });

  test("the sign-in form is completed and submitted with the keyboard only", async ({
    page,
    customer,
  }) => {
    await page.goto("/sign-in");
    // The form replaces a skeleton once loaded; focus only after that.
    await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
    await page.getByLabel("Email", { exact: true }).focus();
    await page.keyboard.type(customer.email);
    await page.keyboard.press("Tab");
    await page.keyboard.type(customer.password);
    const submit = page.getByRole("button", { name: "Sign in" });
    // A password visibility toggle may sit between the field and the button.
    for (let stops = 0; stops < 3; stops += 1) {
      await page.keyboard.press("Tab");
      if (await submit.evaluate((el) => el === document.activeElement)) break;
    }
    await expect(submit).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/account$/);
  });
});
