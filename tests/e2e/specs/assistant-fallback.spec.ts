// NFR-REL-003, AC-044 (SHOP-078): the keyword fallback against a backend that really degrades.
// Runs in the `fallback` Playwright project against `frontend-degraded` (compose.e2e.yaml, profile
// `degraded`), whose backend caps one provider call at 100 tokens: the gatekeeper refuses every turn
// with `budget_exhausted`, so the notice, the cards and their prices all come from the live backend.
// The stubbed variant in `assistant.spec.ts` covers the UI states; nothing is mocked here.
import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import { ask, currentPrice, expectAnswered, productCards, toCents } from "../support/assistant";
import { expectNoExactStock } from "../support/checks";
import { expect, test } from "../support/fixtures";

const NOTICE = "The assistant has reached its usage limit. Showing keyword search results instead.";
const THEMES: Theme[] = ["light", "dark"];
// Every content word is a keyword the catalog can match (the fallback searches them in order).
const QUERY = "laptop";

test("a real budget refusal shows the banner and live keyword cards, and browsing still works", async ({
  page,
  context,
  catalog,
}) => {
  await page.goto("/assistant");
  await ask(page, QUERY);

  // The banner carries the backend's own notice for the real fallback reason.
  await expect(page.getByText(NOTICE)).toBeVisible();
  await expect(page.getByRole("link", { name: "Search the catalog" })).toBeVisible();
  await expectAnswered(page, 1);
  await expect(page.getByText("The assistant could not answer right now")).toHaveCount(0);

  // The cards are the backend's keyword results.
  await expect(productCards(page).first()).toBeVisible();
  const cards = await productCards(page).all();
  expect(cards.length).toBeGreaterThan(0);
  const shown: { slug: string; cents: number }[] = [];
  for (const card of cards) {
    const href = await card.getByRole("link").first().getAttribute("href");
    const slug = /^\/p\/(.+)$/.exec(href ?? "")?.[1] ?? "";
    expect(slug).not.toBe("");
    shown.push({ slug, cents: toCents((await currentPrice(card).textContent()) ?? "") });
  }

  // The same turn over the plain endpoint reports the real reason and the same live prices
  // (the streamed body is not readable by Playwright, so the request is made in the page).
  const reply = await page.evaluate(async (message) => {
    const { csrf_token: token } = await (await fetch("/api/v1/auth/csrf")).json();
    const res = await fetch("/api/v1/assistant/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
      body: JSON.stringify({ message }),
    });
    return { status: res.status, body: await res.json() };
  }, QUERY);
  expect(reply.status).toBe(200);
  expect(reply.body).toMatchObject({ mode: "keyword_fallback", fallback_reason: "budget_exhausted" });
  const apiPrices = new Map<string, number>(
    reply.body.products.map((p: { slug: string; price_cents: number }) => [p.slug, p.price_cents]),
  );
  for (const { slug, cents } of shown) {
    expect(apiPrices.get(slug), `${slug} is a keyword result`).toBe(cents);
  }

  // Every card price equals the price on its product page.
  for (const { slug, cents } of shown) {
    const product = await context.newPage();
    await product.goto(`/p/${slug}`);
    await expect(product.getByRole("heading", { level: 1 })).toBeVisible();
    const onPage = toCents((await currentPrice(product.locator("main")).textContent()) ?? "");
    expect(onPage, `price of ${slug} on its product page`).toBe(cents);
    await product.close();
  }
  await expectNoExactStock(page);

  // AC-044: browsing and search keep working while the assistant is degraded.
  await page.getByRole("link", { name: "Search the catalog" }).click();
  await expect(page).toHaveURL(/\/search\?q=/);
  await expect(page.locator("article").first()).toBeVisible();
  await page.goto(`/c/${catalog.category.slug}`);
  await expect(page.locator("article").first()).toBeVisible();
});

for (const theme of THEMES) {
  test(`the degraded assistant has no serious accessibility violations (${theme} theme)`, async ({ page }) => {
    await useTheme(page, theme);
    await page.goto("/assistant");
    await ask(page, QUERY);
    await expect(page.getByText(NOTICE)).toBeVisible();
    await expect(productCards(page).first()).toBeVisible();
    await expectAnswered(page, 1);
    await expectNoSeriousViolations(page);
  });
}
