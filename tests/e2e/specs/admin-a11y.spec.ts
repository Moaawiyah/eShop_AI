// NFR-ACC-001, AC-032 for the back office: axe (WCAG 2.2 A/AA) on every admin page, light and dark.
import {
  expectNoSeriousViolations,
  useTheme,
  type Theme,
} from "../support/a11y";
import { createCategory, tag } from "../support/admin-data";
import { expect, test } from "../support/admin-fixtures";
import { csvOf, importCsv, waitForJob } from "../support/admin-jobs";
import { ADMIN_PAGES } from "../support/admin-pages";

const THEMES: Theme[] = ["light", "dark"];

for (const theme of THEMES) {
  test.describe(`admin ${theme} theme`, () => {
    for (const def of ADMIN_PAGES) {
      test(`${def.name} has no serious or critical violations`, async ({
        page,
        sample,
      }) => {
        await useTheme(page, theme);
        await page.goto(def.path(sample));
        await expect(
          page.getByRole("heading", { level: 1 }).first(),
        ).toBeVisible();
        await expect(page.locator("html")).toHaveClass(
          theme === "dark" ? /dark/ : /^(?!.*dark)/,
        );
        await expectNoSeriousViolations(page);
      });
    }

    // ui-04: the layout under test exists only in rows, and name length decides the link positions.
    test("price history rows with long product names have no serious or critical violations", async ({
      page,
      api,
    }) => {
      const category = await createCategory(api);
      const t = tag();
      const source = `a11y-${t}`;
      // Long but on one line at this width: a wrapped name is tall enough and would hide the fault.
      const names = [
        `Curved studio monitor with docking station ${t}`,
        `Wireless ergonomic keyboard and trackball set ${t}`,
      ];
      for (const priceCents of [10000, 12550]) {
        const rows = names.map((name, n) => ({
          externalId: `${t}-${n}`,
          name,
          category: category.slug,
          priceCents,
        }));
        const staged = await importCsv(
          api,
          csvOf(rows),
          source,
          `${source}-${priceCents}.csv`,
        );
        await waitForJob(api, staged.jobId, "succeeded");
      }
      await useTheme(page, theme);
      await page.goto(`/admin/price-history?source=${source}`);
      await expect(page.locator("tbody tr")).toHaveCount(names.length);
      await expect(page.locator("html")).toHaveClass(
        theme === "dark" ? /dark/ : /^(?!.*dark)/,
      );
      await expectNoSeriousViolations(page);
    });
  });
}
