// NFR-SEC-015: the search limit counts visitors, not the storefront server. Server-rendered searches
// reach the backend from the frontend container, so before the fix one visitor could use up the quota
// of everybody. Runs in the `ratelimit` project against `frontend-limited` (compose.e2e.yaml, 5 searches
// a minute). The two visitors are the browser and the worker container: two real network addresses.
import { expectNoSeriousViolations } from "../support/a11y";
import { getFromContainer } from "../support/compose";
import { expect, test } from "../support/fixtures";

const LIMIT = 5;
const FRONTEND = "http://frontend-limited:3000";
const BACKEND = "http://backend-limited:8000";

test.use({ baseURL: process.env.LIMITED_BASE_URL ?? "http://127.0.0.1:3200" });
test.describe.configure({ mode: "serial" });

test("a visitor who used up their searches does not block another visitor", async ({ page }) => {
  test.setTimeout(180_000);
  const search = (n: number) => `${FRONTEND}/search?q=laptop&page=${n}`;

  // Visitor one (the worker container) exhausts its own quota with server-rendered searches.
  const first = await getFromContainer("worker", search(1), LIMIT + 1);
  expect(first.map((r) => r.limited)).toEqual([false, false, false, false, false, true]);

  // Naming other addresses does not help visitor one, neither through the storefront ...
  for (const n of [1, 2]) {
    const address = `203.0.113.${n}`;
    const spoofed = { "X-Forwarded-For": address, "X-Real-IP": address, Forwarded: `for=${address}` };
    expect((await getFromContainer("worker", search(1), 1, spoofed))[0]?.limited).toBe(true);
    // ... nor at the backend, which believes the header only from the frontend's address.
    const direct = `${BACKEND}/api/v1/search?q=laptop`;
    expect((await getFromContainer("worker", direct, 1, spoofed))[0]?.status).toBe(429);
  }

  // Visitor two (the browser) still searches. Searches of earlier specs from this address may be in
  // the running one-minute window, so allow it to end.
  await expect(async () => {
    await page.goto("/search?q=laptop");
    await expect(page.getByRole("heading", { name: /Results for/ })).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: 75_000, intervals: [1_000, 10_000] });
});

test("a limited visitor sees the wait and a way back, not the error page", async ({ page }) => {
  test.setTimeout(120_000);
  const alert = page.getByRole("alert").filter({ hasText: "Too many searches" });
  const results = page.getByRole("heading", { name: /Results for/ });
  let limited = false;
  for (let n = 0; n < 2 * LIMIT + 1 && !limited; n += 1) {
    await page.goto("/search?q=laptop");
    await expect(alert.or(results)).toBeVisible();
    limited = await alert.isVisible();
  }
  expect(limited).toBe(true);
  await expect(alert).toContainText(/Please try again in \d+ (second|minute)s?\./);
  await expect(alert.getByRole("link", { name: "Try again" })).toHaveAttribute(
    "href",
    /^\/search\?q=laptop/,
  );
  await expect(page.getByText("Something went wrong")).toHaveCount(0);
  await expectNoSeriousViolations(page);

  // A keyword search inside a category counts against the same quota and shows the same message.
  await page.goto("/c/laptops?q=gaming");
  await expect(alert).toBeVisible();

  // Browsing without a keyword is not limited.
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});
