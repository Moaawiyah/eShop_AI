import { expect, type APIRequestContext } from "@playwright/test";

import { recordSecret } from "./leak-capture";

/**
 * Mailpit's HTTP API on the e2e stack (bound to 127.0.0.1 only). The backend and worker send the mail
 * of the notification queue to this catcher; no mail ever leaves the machine.
 */
const MAILPIT_URL = process.env.E2E_MAILPIT_URL ?? "http://127.0.0.1:8025";

type Summary = { ID: string; Subject: string };

async function search(request: APIRequestContext, recipient: string): Promise<Summary[]> {
  const query = encodeURIComponent(`to:${recipient}`);
  const response = await request.get(`${MAILPIT_URL}/api/v1/search?query=${query}`);
  expect(response.status()).toBe(200);
  return ((await response.json()) as { messages: Summary[] }).messages ?? [];
}

/** Polls until the worker has delivered a message to `recipient`; returns its subject and text. */
export async function waitForMail(
  request: APIRequestContext,
  recipient: string,
  subject: string,
): Promise<string> {
  let text = "";
  await expect
    .poll(
      async () => {
        const match = (await search(request, recipient)).find((m) => m.Subject === subject);
        if (!match) return false;
        const message = await request.get(`${MAILPIT_URL}/api/v1/message/${match.ID}`);
        text = ((await message.json()) as { Text: string }).Text;
        return true;
      },
      { message: `mail "${subject}" for ${recipient}`, timeout: 20_000, intervals: [500, 1000] },
    )
    .toBe(true);
  return text;
}

export async function mailCount(request: APIRequestContext, recipient: string): Promise<number> {
  return (await search(request, recipient)).length;
}

/** The reset link of the email as a path and fragment on the origin under test. */
export function resetPath(text: string): string {
  const match = /(\/reset-password#token=[A-Za-z0-9_-]+)/.exec(text);
  const path = match?.[1];
  expect(path, "reset link in the email").toBeDefined();
  recordSecret("reset-token", path?.split("#token=")[1]);
  return path ?? "";
}
