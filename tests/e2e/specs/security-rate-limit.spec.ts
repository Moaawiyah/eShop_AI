// AC-003: the sixth failed sign-in for one account within a minute is refused.
// Runs alone and last (project `ratelimit`): the lockout also covers the client
// address, so every other sign-in would be refused meanwhile.
import { csrfToken, originOf } from "../support/api";
import { uniqueEmail } from "../support/env";
import { expect, test } from "../support/fixtures";

// Both tests exhaust the same per-address limit: run them one after the other.
test.describe.configure({ mode: "serial" });

test("the sixth failed sign-in within a minute gets 429 with the wait shown", async ({
  page,
  customer,
}) => {
  test.setTimeout(150_000);
  // Failed sign-ins of earlier specs count towards the same per-address window
  // (5 per minute); let it expire so exactly five attempts are allowed.
  await page.waitForTimeout(61_000);
  await page.goto("/sign-in");
  const submit = async (password: string) => {
    await page.getByLabel("Email", { exact: true }).fill(customer.email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
  };

  for (let attempt = 1; attempt <= 5; attempt += 1) {
    await submit(`wrong-password-${attempt}`);
    await expect(page.getByText("Email or password is incorrect.")).toBeVisible();
  }

  const refused = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/auth/sign-in") && r.status() === 429,
  );
  // Even the correct password is refused while limited.
  await submit(customer.password);
  const response = await refused;
  expect(Number(response.headers()["retry-after"])).toBeGreaterThan(0);
  const alert = page.getByText(/Too many attempts\. Please try again in \d+ (second|minute)s?\./);
  await expect(alert).toBeVisible();
  await expect(page).toHaveURL(/\/sign-in/);

  // Leave the address unlocked for the next run (the stack caps the lockout at 60 s).
  await page.waitForTimeout(Number(response.headers()["retry-after"]) * 1000 + 1000);
});

// T-19: a client reaching the frontend directly must not choose the address the
// backend rate-limits on. Failed sign-ins for distinct unknown accounts are
// counted by the per-address limit only, so a rotating spoofed X-Forwarded-For
// must still hit 429 at the threshold (5 per minute).
test("rotating X-Forwarded-For cannot evade the per-address sign-in limit", async ({
  playwright,
  baseURL,
}) => {
  test.setTimeout(150_000);
  const origin = originOf(baseURL ?? "");
  const api = await playwright.request.newContext({ baseURL });
  const token = await csrfToken(api);
  // Let the window of the earlier failed sign-ins expire.
  await new Promise((resolve) => setTimeout(resolve, 61_000));

  const attempt = (n: number) =>
    api.post("/api/v1/auth/sign-in", {
      data: { email: uniqueEmail("xff"), password: `wrong-password-${n}` },
      headers: {
        "x-csrf-token": token,
        origin,
        "x-forwarded-for": `203.0.113.${n}`,
        "x-real-ip": `203.0.113.${n}`,
        forwarded: `for=203.0.113.${n}`,
      },
    });

  for (let n = 1; n <= 5; n += 1) {
    expect((await attempt(n)).status()).toBe(401);
  }
  const refused = await attempt(6);
  expect(refused.status()).toBe(429);
  const wait = Number(refused.headers()["retry-after"]);
  expect(wait).toBeGreaterThan(0);
  await api.dispose();
  // Leave the address unlocked for the next run (the stack caps the lockout at 60 s).
  await new Promise((resolve) => setTimeout(resolve, wait * 1000 + 1000));
});
