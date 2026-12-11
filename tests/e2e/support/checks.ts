import { expect, type Page } from "@playwright/test";

/** NFR-USE-001: the page never scrolls sideways. */
export async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  // The layout viewport (clientWidth), not window.innerWidth: under mobile emulation the browser
  // zooms out to fit wide content, so innerWidth grows with the overflow and would always match.
  const { scrollWidth, clientWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(scrollWidth, "document scrollWidth vs layout viewport").toBeLessThanOrEqual(
    clientWidth,
  );
}

const CARD_NAME =
  /card[\s_-]*(number|no\b)|\bcvv\b|\bcvc\b|security[\s_-]*code|credit[\s_-]*card/i;

/**
 * AC-013: no payment-card inputs. The checkout spec reuses this on every page
 * it visits (only simulated payment methods are allowed).
 */
export async function expectNoCardFields(page: Page): Promise<void> {
  const offenders = await page.evaluate((source) => {
    const pattern = new RegExp(source, "i");
    const bad: string[] = [];
    const fields = document.querySelectorAll("input, textarea, select");
    for (const el of Array.from(fields)) {
      const input = el as HTMLInputElement;
      const autocomplete = (input.getAttribute("autocomplete") ?? "").toLowerCase();
      const labels = Array.from(input.labels ?? []).map((l) => l.textContent ?? "");
      const text = [
        input.name,
        input.id,
        input.placeholder,
        input.getAttribute("aria-label") ?? "",
        ...labels,
      ].join(" ");
      if (autocomplete.startsWith("cc-") || pattern.test(text)) {
        bad.push(`${input.tagName.toLowerCase()}[name=${input.name}]`);
      }
    }
    return bad;
  }, CARD_NAME.source);
  expect(offenders, "payment card inputs on the page").toEqual([]);
}

/** AC-029: availability is a category; no exact stock count in visible text. */
export async function expectNoExactStock(page: Page): Promise<void> {
  const text = await page.locator("body").innerText();
  // Same-line phrases only: a price such as "$279.99" followed by a line break
  // and the "In stock" badge is not a count.
  const exact = text.match(
    /(?<![\d.,$])\b\d+[ \u00a0]+(?:units?[ \u00a0]+)?(?:in stock|left|remaining|available|in inventory)\b|\bonly[ \u00a0]+\d+\b|\bstock[ \u00a0]*(?:level|count|quantity)?[ \u00a0]*[:=][ \u00a0]*\d+/gi,
  );
  expect(exact, "exact stock counts in visible text").toBeNull();
}
