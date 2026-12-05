// AC-002 (CSRF) and mid-flow session expiry. Rate limits: security-rate-limit.spec.ts.
import { csrfToken } from "../support/api";
import { uniquePassword } from "../support/env";
import { expect, test } from "../support/fixtures";

test.describe("CSRF protection through the proxy", () => {
  test("an unsafe request without the token is refused with csrf_failed", async ({ request }) => {
    const response = await request.post("/api/v1/auth/sign-out");
    expect(response.status()).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });

  test("a wrong token is refused even with a valid session", async ({ request }) => {
    await csrfToken(request); // creates the guest session cookie
    const response = await request.post("/api/v1/auth/sign-out", {
      headers: { "x-csrf-token": "not-the-token" },
    });
    expect(response.status()).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });

  test("a forged cross-origin Origin is refused even with a valid token", async ({ request }) => {
    const token = await csrfToken(request);
    const response = await request.post("/api/v1/auth/sign-in", {
      headers: { "x-csrf-token": token, origin: "https://evil.example" },
      data: { email: "nobody@example.test", password: uniquePassword() },
    });
    expect(response.status()).toBe(403);
    expect(((await response.json()) as { code: string }).code).toMatch(
      /origin_not_allowed|csrf_failed/,
    );
  });

  test("a request with the token and the site's own Origin is accepted", async ({
    request,
    baseURL,
  }) => {
    // Sign-out is harmless and, unlike a failed sign-in, does not use up the
    // per-address limit of five failed sign-ins a minute that the suite shares.
    const token = await csrfToken(request);
    const response = await request.post("/api/v1/auth/sign-out", {
      headers: { "x-csrf-token": token, origin: new URL(baseURL ?? "").origin },
    });
    expect(response.status()).toBe(204);
  });
});

test.describe("session expiry mid-flow", () => {
  test("a session removed while on the account page sends the next action to sign-in", async ({
    signedInPage,
    context,
    customer,
  }) => {
    await signedInPage.goto("/account");
    await expect(signedInPage.getByText(customer.email)).toBeVisible();
    await context.clearCookies();

    await signedInPage.getByLabel("Current password").fill(customer.password);
    await signedInPage.getByLabel("New password", { exact: true }).fill(uniquePassword());
    await signedInPage.getByRole("button", { name: "Change password" }).click();
    await expect(signedInPage).toHaveURL(/\/sign-in/);

    await signedInPage.goto("/account");
    await expect(signedInPage).toHaveURL(/\/sign-in\?next=/);
  });
});
