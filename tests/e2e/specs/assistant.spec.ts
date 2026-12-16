// CW-08 (SHOP-068): the shopping assistant on the mock provider. FR-AI-001 to 005, 008, 009, NFR-REL-003.
import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import {
  BUDGET_CENTS,
  LAPTOP_QUERY,
  ask,
  assistantTexts,
  composer,
  currentPrice,
  expectAnswered,
  productCards,
  shoot,
  toCents,
} from "../support/assistant";
import { expectNoExactStock, expectNoHorizontalOverflow } from "../support/checks";
import { expect, test } from "../support/fixtures";

const THEMES: Theme[] = ["light", "dark"];

test("recommends live products, explains, follows up and compares", async ({
  page,
  context,
}, testInfo) => {
  await page.goto("/assistant");
  await expect(page.getByRole("heading", { level: 1, name: "Shopping assistant" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Suggested questions" })).toBeVisible();

  const firstRequest = page.waitForRequest(
    (r) => r.url().endsWith("/api/v1/assistant/messages") && r.method() === "POST",
  );
  await ask(page, LAPTOP_QUERY);
  expect((await firstRequest).postDataJSON()).toMatchObject({ conversation_id: null });

  // 3. Cards appear, each priced like its product page.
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
  for (const { slug, cents } of shown) {
    const product = await context.newPage();
    await product.goto(`/p/${slug}`);
    await expect(product.getByRole("heading", { level: 1 })).toBeVisible();
    const onPage = toCents((await currentPrice(product.locator("main")).textContent()) ?? "");
    expect(onPage, `price of ${slug} on its product page`).toBe(cents);
    await product.close();
  }

  // 4. Everything is within the stated budget.
  for (const { slug, cents } of shown) {
    expect(cents, `${slug} within $1,500`).toBeLessThanOrEqual(BUDGET_CENTS);
  }
  await expectNoExactStock(page);

  // 5. An explanation is shown.
  await expectAnswered(page, 1);
  expect(((await assistantTexts(page).first().textContent()) ?? "").trim().length).toBeGreaterThan(10);
  await shoot(page, `assistant-${testInfo.project.name}-light-answer`);

  // 6. A follow-up continues the same conversation.
  const followUp = page.waitForRequest(
    (r) => r.url().endsWith("/api/v1/assistant/messages") && r.method() === "POST",
  );
  await ask(page, "Which of these is the lightest?");
  expect((await followUp).postDataJSON().conversation_id).toEqual(expect.any(String));
  await expectAnswered(page, 2);
  await expectNoHorizontalOverflow(page);

  // 7. "Compare these" opens the compare page with the suggested products.
  const compare = page.getByRole("link", { name: "Compare these" }).first();
  const target = (await compare.getAttribute("href")) ?? "";
  expect(target).toContain("/compare?products=");
  await compare.click();
  await expect(page).toHaveURL(/\/compare\?products=/);
  await expect(page.getByRole("heading", { level: 1, name: "Compare products" })).toBeVisible();
  const slugs = decodeURIComponent(target.split("products=")[1] ?? "").split(",");
  expect(slugs.length).toBeGreaterThanOrEqual(2);
  for (const slug of slugs) {
    expect(shown.map((s) => s.slug), "compared products were recommended").toContain(slug);
    await expect(page.locator(`main a[href="/p/${slug}"]`).first()).toBeVisible();
  }
});

test("a new conversation clears the chat and starts again", async ({ page }) => {
  await page.goto("/assistant");
  await ask(page, LAPTOP_QUERY);
  await expect(productCards(page).first()).toBeVisible();
  const reset = page.waitForResponse(
    (r) => r.url().includes("/api/v1/assistant/conversations/") && r.request().method() === "DELETE",
  );
  await page.getByRole("button", { name: "New conversation" }).click();
  expect((await reset).status()).toBe(204);
  await expect(page.getByRole("list", { name: "Suggested questions" })).toBeVisible();
  await expect(productCards(page)).toHaveCount(0);
  await expect(composer(page)).toBeFocused();
});

test("with the assistant unavailable a keyword-search banner appears and browsing still works", async ({
  page,
  catalog,
}) => {
  // Deterministic stand-in for an unavailable provider: the API contract's keyword_fallback reply.
  await page.route("**/api/v1/assistant/messages", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        conversation_id: "e2e-fallback-conversation",
        mode: "keyword_fallback",
        intent: null,
        message: "The assistant is not available right now.",
        products: [],
        comparison: null,
        notice: "Showing keyword search instead of the assistant.",
        fallback_reason: "provider_unavailable",
        budget_cents: null,
        suggestions: [],
      }),
    });
  });
  await page.goto("/assistant");
  await ask(page, catalog.search.term);
  await expect(page.getByText("Showing keyword search instead of the assistant.")).toBeVisible();
  await page.getByRole("link", { name: "Search the catalog" }).click();
  await expect(page).toHaveURL(/\/search\?q=/);
  await expect(page.locator("article").first()).toBeVisible();
  await page.goto(`/c/${catalog.category.slug}`);
  await expect(page.locator("article").first()).toBeVisible();
});

test("the search page offers the assistant and the header links to it", async ({ page, catalog }, testInfo) => {
  await page.goto(`/search?q=${encodeURIComponent(catalog.search.term)}`);
  await page.getByRole("link", { name: "Ask the assistant" }).click();
  await expect(page).toHaveURL(/\/assistant$/);
  if (testInfo.project.name === "mobile") {
    await page.getByRole("button", { name: "Open menu" }).click();
    await expect(
      page.getByRole("navigation", { name: "Mobile" }).getByRole("link", { name: "AI assistant" }),
    ).toBeVisible();
  } else {
    await expect(
      page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "AI assistant" }),
    ).toHaveAttribute("aria-current", "page");
  }
});

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    test("the empty and answered assistant have no serious accessibility violations", async ({
      page,
    }, testInfo) => {
      await useTheme(page, theme);
      await page.goto("/assistant");
      await expect(page.getByRole("list", { name: "Suggested questions" })).toBeVisible();
      await expect(page.locator("html")).toHaveClass(theme === "dark" ? /dark/ : /^(?!.*dark)/);
      await expectNoSeriousViolations(page);
      await expectNoHorizontalOverflow(page);
      await shoot(page, `assistant-${testInfo.project.name}-${theme}-empty`);

      await ask(page, LAPTOP_QUERY);
      await expect(productCards(page).first()).toBeVisible();
      await expectAnswered(page, 1);
      await expectNoSeriousViolations(page);
      await expectNoHorizontalOverflow(page);
      await shoot(page, `assistant-${testInfo.project.name}-${theme}-answer`);
    });
  });
}
