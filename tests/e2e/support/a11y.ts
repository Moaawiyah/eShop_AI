import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export type Theme = "light" | "dark";

/** Stores the theme the way next-themes does, before any page script runs. */
export async function useTheme(page: Page, theme: Theme): Promise<void> {
  await page.addInitScript((value) => {
    try {
      window.localStorage.setItem("theme", value);
    } catch {
      /* storage unavailable: the theme check in the spec fails instead */
    }
  }, theme);
}

/**
 * Rules excluded because of a reported application defect, each covered by an
 * expected-failure test that fails (and so prompts removal here) once fixed:
 * - `label-content-name-mismatch` (WCAG 2.5.3): the "Add to compare" button's
 *   aria-label ("Compare <name>") does not contain its visible text.
 *   See specs/known-defects.spec.ts.
 */
const KNOWN_APP_VIOLATIONS = ["label-content-name-mismatch"];

/** WCAG 2.2 A and AA scan; fails on serious or critical violations (AC-032). */
export async function expectNoSeriousViolations(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .disableRules(KNOWN_APP_VIOLATIONS)
    .analyze();
  const blocking = violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({
      rule: v.id,
      impact: v.impact,
      help: v.help,
      nodes: v.nodes.slice(0, 3).map((n) => n.target.join(" ")),
    }));
  expect(blocking, "serious or critical accessibility violations").toEqual([]);
}
