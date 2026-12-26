// SHOP-082 (OWASP review M-1, NFR-SEC-008): per-request nonce CSP without script `'unsafe-inline'`.
// Every page must send a policy whose script-src has no 'unsafe-inline', stamp the same nonce on every
// inline and external script it emits (Next bootstrap, the next-themes script), raise no CSP violation
// while hydrating, and keep the theme flash-free.
import { useTheme } from "../support/a11y";
import { expect, test } from "../support/fixtures";
import type { Page } from "@playwright/test";

type PageDef = { name: string; path: (slug: { category: string; product: string }) => string };

const PAGES: PageDef[] = [
  { name: "home", path: () => "/" },
  { name: "listing", path: (s) => `/c/${s.category}` },
  { name: "product", path: (s) => `/p/${s.product}` },
  { name: "sign-in", path: () => "/sign-in" },
  { name: "assistant", path: () => "/assistant" },
];

function scriptSrc(csp: string): string {
  const found = csp.split(";").map((d) => d.trim()).find((d) => d.startsWith("script-src "));
  if (!found) throw new Error(`no script-src in: ${csp}`);
  return found;
}

/** Records CSP violations (console and the DOM event) before any page script runs. */
async function recordViolations(page: Page): Promise<() => Promise<string[]>> {
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (/content security policy|refused to (execute|load|apply)/i.test(message.text())) {
      consoleErrors.push(message.text());
    }
  });
  await page.addInitScript(() => {
    const w = window as unknown as { __cspViolations: string[] };
    w.__cspViolations = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      w.__cspViolations.push(`${event.violatedDirective} ${event.blockedURI}`);
    });
  });
  return async () => [
    ...consoleErrors,
    ...(await page.evaluate(() => (window as unknown as { __cspViolations: string[] }).__cspViolations)),
  ];
}

test.describe("nonce-based Content-Security-Policy", () => {
  for (const def of PAGES) {
    test(`${def.name}: strict script-src, matching nonces, no violations`, async ({
      page,
      catalog,
    }) => {
      const violations = await recordViolations(page);
      const path = def.path({ category: catalog.category.slug, product: catalog.product.slug });
      const response = await page.goto(path);
      const csp = response?.headers()["content-security-policy"] ?? "";

      const script = scriptSrc(csp);
      expect(script).not.toContain("'unsafe-inline'");
      expect(script).not.toContain("'unsafe-eval'");
      expect(script).toContain("'strict-dynamic'");
      const headerNonce = /'nonce-([^']+)'/.exec(script)?.[1];
      expect(headerNonce, "the policy carries a nonce").toBeTruthy();

      // A second request gets its own nonce, and every script tag in its HTML carries it.
      const second = await page.request.get(path);
      const secondNonce = /'nonce-([^']+)'/.exec(
        scriptSrc(second.headers()["content-security-policy"] ?? ""),
      )?.[1];
      expect(secondNonce).toBeTruthy();
      expect(secondNonce).not.toBe(headerNonce);
      const html = await second.text();
      const tags = html.match(/<script\b[^>]*>/g) ?? [];
      expect(tags.length).toBeGreaterThan(0);
      for (const tag of tags) {
        expect(tag, "every script tag carries the request nonce").toContain(`nonce="${secondNonce}"`);
      }
      // At least one inline script exists (Next flight data and the theme script) and is covered too.
      expect(html).toMatch(/<script nonce="[^"]+">/);

      // The page hydrated under the policy.
      await expect(page.locator("body")).toBeVisible();
      expect(await violations()).toEqual([]);
    });
  }

  test("a parser-inserted inline script without the nonce is blocked", async ({ page }) => {
    // Simulates stored XSS: the document comes back with an extra inline script (no nonce).
    await page.route("**/sign-in", async (route) => {
      const response = await route.fetch();
      const body = (await response.text()).replace(
        "</body>",
        "<script>window.__injected = true</script></body>",
      );
      await route.fulfill({ response, body });
    });
    const violations = await recordViolations(page);
    await page.goto("/sign-in");
    expect(
      await page.evaluate(() => (window as unknown as { __injected?: boolean }).__injected),
    ).toBeUndefined();
    expect((await violations()).some((v) => v.startsWith("script-src"))).toBe(true);
  });

  for (const theme of ["dark", "light"] as const) {
    test(`stored ${theme} theme is applied before first paint (no flash)`, async ({ page }) => {
      await useTheme(page, theme);
      await page.addInitScript(() => {
        // Runs when the parser has finished the document, before React hydrates in practice
        // (the theme script is inline and blocking, so the class is set by then or never).
        document.addEventListener("DOMContentLoaded", () => {
          (window as unknown as { __themeAtParse: string }).__themeAtParse =
            document.documentElement.className;
        });
        // And at the first frame that shows any content: the class must already be right. An earlier
        // frame can fall between the arrival of `<body>` and of the script, with nothing on the page.
        const atFirstContent = () => {
          if (!document.body?.innerText.trim()) return void requestAnimationFrame(atFirstContent);
          (window as unknown as { __themeAtFrame: string }).__themeAtFrame =
            document.documentElement.className;
        };
        requestAnimationFrame(atFirstContent);
      });
      const violations = await recordViolations(page);
      await page.goto("/");
      await page.waitForFunction(() => "__themeAtFrame" in window);
      const seen = await page.evaluate(() => {
        const w = window as unknown as { __themeAtParse?: string; __themeAtFrame?: string };
        return [w.__themeAtParse ?? "", w.__themeAtFrame ?? ""];
      });
      for (const classes of seen) {
        if (theme === "dark") expect(classes).toMatch(/\bdark\b/);
        else expect(classes).not.toMatch(/\bdark\b/);
      }
      expect(await violations()).toEqual([]);
    });
  }

  test("the theme toggle still switches the theme under the policy", async ({ page }) => {
    const violations = await recordViolations(page);
    await page.emulateMedia({ colorScheme: "light" }); // default theme is "system"
    await page.goto("/");
    await expect(page.locator("html")).not.toHaveClass(/dark/);
    await page.getByRole("button", { name: "Change theme" }).click();
    await page.getByRole("menuitemradio", { name: "Dark" }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await page.reload();
    await expect(page.locator("html")).toHaveClass(/dark/);
    expect(await violations()).toEqual([]);
  });
});
