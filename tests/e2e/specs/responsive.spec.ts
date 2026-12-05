// NFR-USE-001: no horizontal scrolling from 360 px to 1920 px; mobile navigation works.
import { expectNoCardFields, expectNoHorizontalOverflow } from "../support/checks";
import { expect, test } from "../support/fixtures";

const WIDTHS = [360, 1920] as const;

for (const width of WIDTHS) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height: 900 } });

    test("main pages do not overflow horizontally", async ({ page, catalog }) => {
      const paths = [
        "/",
        `/c/${catalog.category.slug}`,
        `/search?q=${encodeURIComponent(catalog.search.term)}`,
        `/p/${catalog.product.slug}`,
        // /compare at 360 px overflows: see specs/known-defects.spec.ts.
        ...(width > 360
          ? [`/compare?products=${catalog.compare.map((p) => p.slug).join(",")}`]
          : []),
        "/sign-in",
        "/register",
        "/search?q=zzqxjv-no-such-product",
      ];
      for (const path of paths) {
        await page.goto(path);
        await expect(page.getByRole("heading").first()).toBeVisible();
        await page.waitForLoadState("networkidle");
        await expectNoHorizontalOverflow(page);
        await expectNoCardFields(page);
      }
    });
  });
}

test("the account page does not overflow when signed in", async ({ signedInPage }) => {
  for (const width of WIDTHS) {
    await signedInPage.setViewportSize({ width, height: 900 });
    await signedInPage.goto("/account");
    await expect(signedInPage.getByRole("heading", { name: "Your account" })).toBeVisible();
    await expectNoHorizontalOverflow(signedInPage);
  }
});

test.describe("mobile navigation", () => {
  test.use({ viewport: { width: 360, height: 740 } });

  test("the menu drawer reaches a category", async ({ page, catalog }) => {
    await page.goto("/");
    await expect(page.getByRole("navigation", { name: "Primary" })).toBeHidden();
    await page.getByRole("button", { name: "Open menu" }).click();
    const nav = page.getByRole("navigation", { name: "Mobile" });
    await expect(nav).toBeVisible();
    await nav.getByRole("link", { name: catalog.category.name }).first().click();
    await expect(page).toHaveURL(new RegExp(`/c/${catalog.category.slug}`));
    await expect(nav).toBeHidden();
  });

  test("filters are reachable in a drawer and the search box stays usable", async ({
    page,
    catalog,
  }) => {
    await page.goto(`/c/${catalog.category.slug}`);
    await expect(page.getByRole("complementary", { name: "Filters" })).toBeHidden();
    await page.getByRole("button", { name: /^Filters/ }).click();
    await expect(page.getByRole("dialog", { name: "Filters" })).toBeVisible();
    await page.getByRole("button", { name: "Show results" }).click();
    await expect(page.getByRole("dialog", { name: "Filters" })).toBeHidden();
    await expect(page.getByRole("searchbox", { name: "Search products" })).toBeVisible();
  });
});
