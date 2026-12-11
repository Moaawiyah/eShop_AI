// NFR-ACC-001, AC-032 for the back office: axe (WCAG 2.2 A/AA) on every admin page, light and dark.
import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import { expect, test } from "../support/admin-fixtures";
import { ADMIN_PAGES } from "../support/admin-pages";

const THEMES: Theme[] = ["light", "dark"];

for (const theme of THEMES) {
  test.describe(`admin ${theme} theme`, () => {
    for (const def of ADMIN_PAGES) {
      test(`${def.name} has no serious or critical violations`, async ({ page, sample }) => {
        await useTheme(page, theme);
        await page.goto(def.path(sample));
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
        await expect(page.locator("html")).toHaveClass(theme === "dark" ? /dark/ : /^(?!.*dark)/);
        await expectNoSeriousViolations(page);
      });
    }
  });
}
