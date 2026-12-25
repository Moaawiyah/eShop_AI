/**
 * Not part of the suite: scripts/e2e_capture_check.py runs it to prove the browser capture. It writes
 * one canary through each channel, from three different ways of opening a page. No stack, no network.
 */
import { expect, test } from "../support/fixtures";

const ORIGIN = "http://capture.invalid";
const canary = (name: string) => process.env[`E2E_CANARY_${name}`] ?? "";

test("canaries reach the browser log", async ({ page, browser }) => {
  await page.setContent("<p>capture check</p>");
  await page.evaluate((value) => console.log("state", { nested: { value } }), canary("CONSOLE"));

  const context = await browser.newContext();
  const second = await context.newPage();
  const thrown = context.waitForEvent("weberror");
  await second.evaluate((value) => {
    setTimeout(() => {
      throw new Error(`failed for ${value}`);
    });
  }, canary("ERROR"));
  await thrown;
  await context.close();

  const third = await browser.newPage(); // a context of its own, left open on purpose
  await third.route(`${ORIGIN}/**`, (route) =>
    route.request().url().includes("/lost")
      ? route.abort()
      : route.fulfill({ contentType: "text/html", body: "<p>ok</p>" }),
  );
  await third.goto(`${ORIGIN}/`);
  const failed = third.waitForEvent("requestfailed");
  await third.evaluate((value) => void fetch(`/lost?ticket=${value}`).catch(() => {}), canary("URL"));
  expect((await failed).url()).toContain("/lost");
});
