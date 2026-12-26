// CW-08 (SHOP-068): the shopping assistant on the mock provider. FR-AI-001 to 005, 008, 009, NFR-REL-003.
// The e2e stack streams answers (SHOP-071): the first tests below run over the validated event stream,
// the last ones prove status-then-cards, Stop and the fallback to the plain POST.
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
import type { Page, Request, Response } from "@playwright/test";

const THEMES: Theme[] = ["light", "dark"];
const STREAM = "/api/v1/assistant/messages/stream";
const PLAIN = "/api/v1/assistant/messages";
const isPost = (path: string) => (r: Request) => r.url().endsWith(path) && r.method() === "POST";
const isPostResponse = (path: string) => (r: Response) =>
  r.url().endsWith(path) && r.request().method() === "POST";
const stopButton = (page: Page) => page.getByRole("button", { name: /^Stop/ });
// The retryable error of the chat (the page also has an empty route announcer with role "alert").
const chatError = (page: Page) => page.getByText("The assistant could not answer right now");

test("recommends live products, explains, follows up and compares", async ({
  page,
  context,
}, testInfo) => {
  await page.goto("/assistant");
  await expect(page.getByRole("heading", { level: 1, name: "Shopping assistant" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Suggested questions" })).toBeVisible();

  const firstRequest = page.waitForRequest(isPost(STREAM));
  await ask(page, LAPTOP_QUERY);
  expect((await firstRequest).postDataJSON()).toMatchObject({ conversation_id: null });

  // 3. Cards appear, each priced like its product page.
  await expectAnswered(page, 1);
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
  const followUp = page.waitForRequest(isPost(STREAM));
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

test("a streamed turn shows progress, then validated cards, and ends like a plain reply", async ({
  page,
}) => {
  // Record what a user, or a screen reader, is shown: the status line and the first card, in order.
  await page.addInitScript(() => {
    const timeline: string[] = [];
    (window as unknown as { __timeline: string[] }).__timeline = timeline;
    const note = (entry: string) => {
      if (timeline.at(-1) !== entry) timeline.push(entry);
    };
    new MutationObserver(() => {
      const log = document.querySelector('[role="log"]');
      const status = log?.querySelector('[role="status"]')?.textContent?.trim();
      if (status) note(`status:${status}`);
      if (log?.querySelector('[aria-label="Answer in progress"] article')) note("cards");
      if (log?.querySelector('[data-testid="assistant-text"]') && !log.querySelector('[aria-label="Answer in progress"]')) note("final");
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await page.goto("/assistant");
  const request = page.waitForRequest(isPost(STREAM));
  const response = page.waitForResponse(isPostResponse(STREAM));
  await ask(page, LAPTOP_QUERY);

  expect((await request).headers()["x-csrf-token"], "streaming sends the CSRF header").toBeTruthy();
  const stream = await response;
  expect(stream.headers()["content-type"]).toContain("text/event-stream");
  expect(stream.headers()["cache-control"]).toContain("no-transform");
  await expect(stopButton(page)).toBeVisible();
  await expect(productCards(page).first()).toBeVisible();
  await expectAnswered(page, 1);
  await expect(stopButton(page)).toHaveCount(0);

  const timeline = await page.evaluate(() => (window as unknown as { __timeline: string[] }).__timeline);
  const at = (entry: string) => timeline.indexOf(entry);
  const statuses = timeline.filter((e) => e.startsWith("status:"));
  expect(at("status:Understanding your request…"), JSON.stringify(timeline)).toBeGreaterThanOrEqual(0);
  expect(at("status:Searching the catalog…")).toBeGreaterThan(at("status:Understanding your request…"));
  expect(at("status:Writing the answer…")).toBeGreaterThan(at("status:Searching the catalog…"));
  expect(at("cards")).toBeGreaterThan(at("status:Writing the answer…"));
  expect(at("final")).toBeGreaterThan(at("cards"));
  // The status line only ever shows the typing text and the four stage texts: chunks never change it.
  expect([...new Set(statuses)], JSON.stringify(timeline)).toEqual([
    "status:The assistant is typing…",
    "status:Understanding your request…",
    "status:Searching the catalog…",
    "status:Writing the answer…",
  ]);

  // The wire order is status, then cards (validated), then text, then done; nothing else.
  // (Chromium drops the body of a streamed response, so the same request is read in the page.)
  const body = await page.evaluate(async (message) => {
    const { csrf_token: token } = await (await fetch("/api/v1/auth/csrf")).json();
    const res = await fetch("/api/v1/assistant/messages/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
      body: JSON.stringify({ message }),
    });
    return res.text();
  }, LAPTOP_QUERY);
  const order = [...body.matchAll(/^event: (\w+)$/gm)].map((m) => m[1]);
  expect(order[0]).toBe("status");
  expect(order.at(-1)).toBe("done");
  expect(order.indexOf("products")).toBeGreaterThan(order.lastIndexOf("status"));
  expect(order.indexOf("message")).toBeGreaterThan(order.indexOf("products"));
  expect(new Set(order)).toEqual(new Set(["status", "products", "message", "done"]));
  await expectNoExactStock(page);
});

test("Stop cancels a streamed answer with the keyboard and the assistant keeps working", async ({
  page,
}) => {
  await page.goto("/assistant");
  const aborted = page.waitForEvent("requestfailed", (r) => r.url().endsWith(STREAM));
  await ask(page, LAPTOP_QUERY);

  const stop = stopButton(page);
  await expect(page.getByRole("log", { name: "Conversation" }).getByRole("status")).toContainText(
    /Understanding|Searching|Writing/,
  );
  await stop.focus();
  await expect(stop).toBeFocused();
  await page.keyboard.press("Enter");

  await expect(page.getByText(/You stopped this answer/)).toBeVisible();
  await expect(stop).toHaveCount(0);
  await expect(chatError(page)).toHaveCount(0); // stopping is not an error
  await expect(composer(page)).toBeFocused();
  expect((await aborted).failure()?.errorText ?? "").toMatch(/ABORT/i);
  await expect(productCards(page)).toHaveCount(0);
  await expect(assistantTexts(page)).toHaveCount(0); // nothing half-finished was kept

  // The session is healthy: the same question now runs to the end.
  await ask(page, LAPTOP_QUERY);
  await expect(productCards(page).first()).toBeVisible();
  await expectAnswered(page, 1);
});

test("if the stream is not available (never admitted), the plain POST answers the same question", async ({ page }) => {
  await page.route(`**${STREAM}`, (route) =>
    route.fulfill({
      status: 404,
      contentType: "application/problem+json",
      body: JSON.stringify({ code: "streaming_disabled", title: "Off", status: 404 }),
    }),
  );
  await page.goto("/assistant");
  const plain = page.waitForRequest(isPost(PLAIN));
  await ask(page, LAPTOP_QUERY);
  expect((await plain).postDataJSON()).toMatchObject({ message: LAPTOP_QUERY });
  await expect(productCards(page).first()).toBeVisible();
  await expectAnswered(page, 1);
  await expect(chatError(page)).toHaveCount(0);
});

test("a new conversation clears the chat and starts again", async ({ page }) => {
  await page.goto("/assistant");
  await ask(page, LAPTOP_QUERY);
  await expectAnswered(page, 1); // the answer is complete, so the conversation has an ID to delete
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
  // The stream route is switched off too, so the chat falls back to the plain POST, which is mocked here.
  await page.route(`**${STREAM}`, (route) =>
    route.fulfill({
      status: 404,
      contentType: "application/problem+json",
      body: JSON.stringify({ code: "streaming_disabled", title: "Off", status: 404 }),
    }),
  );
  await page.route(`**${PLAIN}`, async (route) => {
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
        min_budget_cents: null,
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
      // While the answer is streaming (Stop is available) the page is accessible too.
      await expect(stopButton(page)).toBeVisible();
      // "New conversation" fades from disabled to enabled when a turn starts; scan after it settled.
      await expect(page.getByRole("button", { name: "New conversation" })).toHaveCSS("opacity", "1");
      await expectNoSeriousViolations(page);
      await expectNoHorizontalOverflow(page);
      await shoot(page, `assistant-${testInfo.project.name}-${theme}-streaming`);
      await expect(productCards(page).first()).toBeVisible();
      await expectAnswered(page, 1);
      await expectNoSeriousViolations(page);
      await expectNoHorizontalOverflow(page);
      await shoot(page, `assistant-${testInfo.project.name}-${theme}-answer`);
    });
  });
}
