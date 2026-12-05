// AC-003: the sixth failed sign-in for one account within a minute is refused.
// Runs alone and last (project `ratelimit`): the lockout also covers the client
// address, so every other sign-in would be refused meanwhile.
import { expect, test } from "../support/fixtures";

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
