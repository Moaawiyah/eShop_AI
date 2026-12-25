// ui-01, NFR-USE-002: a staff account that opens a customer-only page is told why and where to go,
// instead of the error page. The server still refuses; axe covers the notice in both themes.
import {
  expectNoSeriousViolations,
  useTheme,
  type Theme,
} from "../support/a11y";
import { expect, test } from "../support/admin-fixtures";

const PAGES = [
  "/cart",
  "/checkout",
  "/account/orders",
  "/account/addresses",
  "/account/wishlist",
  "/account",
];

for (const theme of ["light", "dark"] as Theme[]) {
  test(`staff get an explanation on customer pages, ${theme} theme`, async ({
    page,
  }) => {
    await useTheme(page, theme);
    for (const path of PAGES) {
      await page.goto(path);
      await expect(
        page.getByRole("heading", { name: "This is a staff account" }),
      ).toBeVisible();
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expect(page.getByText("Something went wrong")).toHaveCount(0);
      await expectNoSeriousViolations(page);
    }
    await page.getByRole("link", { name: "Go to the admin area" }).click();
    await expect(page).toHaveURL(/\/admin/);
  });
}
