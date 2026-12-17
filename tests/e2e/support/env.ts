import { randomBytes } from "node:crypto";

import { recordSecret } from "./leak-capture";

export type Customer = { email: string; password: string; name: string };

/** Synthetic identities only: `.test` is reserved and never delivers mail. */
export function uniqueEmail(prefix = "e2e"): string {
  const email = `${prefix}-${randomBytes(6).toString("hex")}@example.test`;
  recordSecret("email", email); // personal data: must not reach a log either (NFR-PRIV-002)
  return email;
}

/** A long random passphrase: passes the 12-128 character policy and is not a common password. */
export function uniquePassword(): string {
  const password = `Pw-${randomBytes(12).toString("hex")}-e2e`;
  recordSecret("password", password);
  return password;
}

export function newCustomer(): Customer {
  return {
    email: uniqueEmail(),
    password: uniquePassword(),
    name: `E2E Shopper ${randomBytes(2).toString("hex")}`,
  };
}
