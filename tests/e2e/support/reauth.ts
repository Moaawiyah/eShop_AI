import type { Page } from "@playwright/test";

import { expect } from "./fixtures";

/**
 * Role grants and revocations and account disabling need a recent re-authentication (SHOP-047,
 * `REAUTH_WINDOW_MINUTES`). Each worker's administrator signs in once, so on a long run the app may
 * ask "Confirm it is you" first. Wait until the change has gone through (`done`) or the prompt has
 * appeared; answer the prompt with the administrator's password, then let the change finish.
 */
export async function confirmIdentityIfAsked(
  page: Page,
  password: string,
  done: () => Promise<boolean>,
): Promise<void> {
  const prompt = page.getByRole("alertdialog", { name: "Confirm it is you" });
  await expect
    .poll(async () => (await prompt.isVisible()) || (await done()), {
      timeout: 10_000,
    })
    .toBe(true);
  if (!(await prompt.isVisible())) return;
  await prompt.getByLabel("Password").fill(password);
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(prompt).toBeHidden();
}
