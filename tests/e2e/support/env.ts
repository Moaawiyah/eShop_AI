import { randomBytes } from "node:crypto";

export type Customer = { email: string; password: string; name: string };

/** Synthetic identities only: `.test` is reserved and never delivers mail. */
export function uniqueEmail(prefix = "e2e"): string {
  return `${prefix}-${randomBytes(6).toString("hex")}@example.test`;
}

/** A long random passphrase: passes the 12-128 character policy and is not a common password. */
export function uniquePassword(): string {
  return `Pw-${randomBytes(12).toString("hex")}-e2e`;
}

export function newCustomer(): Customer {
  return {
    email: uniqueEmail(),
    password: uniquePassword(),
    name: `E2E Shopper ${randomBytes(2).toString("hex")}`,
  };
}
