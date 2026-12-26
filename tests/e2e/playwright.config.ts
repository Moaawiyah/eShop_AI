import { defineConfig, devices } from "@playwright/test";

/** Frontend origin of the stack under test; pass `BASE_URL` (default: Compose frontend). */
const baseURL = process.env.BASE_URL ?? "http://127.0.0.1:3000";
const ci = Boolean(process.env.CI);
// SHOP-082 (AC-036): the repository is public, so CI does not record what must not be published.
// Nearly every spec signs in or receives a token: no trace (it holds the network traffic), no video,
// no HTML report (its steps repeat typed values) and no page snapshot (it holds input values).
// Screenshots stay, except in the two-factor specs. Local runs keep everything.
if (ci) process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";

// The rate-limit specs lock the client address for a minute, so they run alone
// and last (the `ratelimit` project depends on the others).
const RATE_LIMIT_SPEC = /security-(rate|search)-limit\.spec\.ts/;
// Specs that must also pass on a 360 px touch viewport (NFR-USE-001).
const MOBILE_SPECS = /(browse|assistant|filters|product|responsive|cart|checkout|orders|account|wishlist|commerce-pages|admin-products|admin-orders|admin-responsive)\.spec\.ts/;

// Real degradation (SHOP-078): runs against `frontend-degraded` (compose profile `degraded`), whose
// backend refuses every assistant turn on the token cap. Other projects must not run it.
const FALLBACK_SPEC = /assistant-fallback\.spec\.ts/;
const fallbackURL = process.env.FALLBACK_BASE_URL ?? "http://127.0.0.1:3100";

const RESILIENCE_SPEC = /resilience\.spec\.ts/;

const desktopViewport = { width: 1280, height: 800 };

export default defineConfig({
  testDir: "./specs",
  timeout: 30_000,
  expect: { timeout: 7_000 },
  fullyParallel: true,
  forbidOnly: ci,
  retries: ci ? 1 : 0,
  workers: ci ? 2 : undefined,
  // CI sets PLAYWRIGHT_JSON_OUTPUT_FILE so scripts/check_skips.py can compare skips with
  // tests/e2e/skip-allowlist.json and report flaky tests (SHOP-078).
  reporter: [
    ["list"],
    ...(ci ? [] : ([["html", { open: "never" }]] as const)),
    ...(process.env.PLAYWRIGHT_JSON_OUTPUT_FILE
      ? ([["json", { outputFile: process.env.PLAYWRIGHT_JSON_OUTPUT_FILE }]] as const)
      : []),
  ],
  use: {
    baseURL,
    locale: "en-US",
    trace: ci ? "off" : "retain-on-failure",
    screenshot: "only-on-failure",
    video: ci ? "off" : "retain-on-failure",
  },
  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], viewport: desktopViewport },
      testIgnore: [RATE_LIMIT_SPEC, FALLBACK_SPEC, RESILIENCE_SPEC],
    },
    {
      name: "mobile",
      use: { ...devices["Pixel 5"], viewport: { width: 360, height: 740 } },
      testMatch: MOBILE_SPECS,
    },
    {
      name: "fallback",
      use: { ...devices["Desktop Chrome"], viewport: desktopViewport, baseURL: fallbackURL },
      testMatch: FALLBACK_SPEC,
    },
    {
      name: "ratelimit",
      use: { ...devices["Desktop Chrome"], viewport: desktopViewport },
      testMatch: RATE_LIMIT_SPEC,
      dependencies: ["desktop", "mobile"],
      timeout: 150_000,
    },
    {
      // Real outages (SHOP-078): stops Redis and pauses PostgreSQL, so it runs last, alone and without
      // retries (a retry would hit a half-restored stack). Every other project must have finished.
      name: "resilience",
      use: { ...devices["Desktop Chrome"], viewport: desktopViewport },
      testMatch: RESILIENCE_SPEC,
      dependencies: ["desktop", "mobile", "fallback", "ratelimit"],
      fullyParallel: false,
      workers: 1,
      retries: 0,
      timeout: 240_000,
    },
  ],
});
