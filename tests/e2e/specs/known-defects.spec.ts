// Application defects found by this suite, kept as expected failures (`test.fail`)
// so they stay visible: when one is fixed the test starts passing, Playwright
// reports it as failed, and the matching exclusion can be removed.
import { expectNoHorizontalOverflow } from "../support/checks";
import { expect, test } from "../support/fixtures";

test("DEFECT: the compare toggle's accessible name contains its visible text (WCAG 2.5.3)", async ({
  page,
  catalog,
}) => {
  test.fail(true, "aria-label 'Compare <name>' omits the visible text 'Add to compare'");
  await page.goto(`/c/${catalog.category.slug}`);
  const button = page.locator("article button[aria-pressed]").first();
  const visible = (await button.innerText()).trim();
  const name = (await button.getAttribute("aria-label")) ?? "";
  expect(name.toLowerCase()).toContain(visible.toLowerCase());
});

test("DEFECT: the compare page does not scroll horizontally at 360 px (NFR-USE-001)", async ({
  page,
  catalog,
}) => {
  test.fail(true, "the comparison table widens the document (scrollWidth 542 at 360 px)");
  await page.setViewportSize({ width: 360, height: 900 });
  await page.goto(`/compare?products=${catalog.compare.map((p) => p.slug).join(",")}`);
  await expect(page.getByRole("table")).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
