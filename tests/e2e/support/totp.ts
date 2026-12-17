import { createHmac } from "node:crypto";

import type { APIRequestContext } from "@playwright/test";

import { BACKEND_URL } from "./compose";

const STEP_SECONDS = 30;
const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function base32Decode(secret: string): Buffer {
  let bits = "";
  for (const char of secret.replace(/[\s=]/g, "").toUpperCase()) {
    bits += ALPHABET.indexOf(char).toString(2).padStart(5, "0");
  }
  const bytes = bits.match(/.{8}/g) ?? [];
  return Buffer.from(bytes.map((b) => parseInt(b, 2)));
}

/** RFC 6238 code (HMAC-SHA1, 6 digits, 30 s) for the given time step. */
export function totpAtStep(secret: string, step: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", base32Decode(secret)).update(counter).digest();
  const offset = (digest[digest.length - 1] ?? 0) & 0x0f;
  const value = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}

/**
 * The server's current TOTP step, from the `Date` header of the backend. The server's clock decides
 * whether a code is valid (the browser clock is irrelevant), so the test reads that clock instead of
 * its own: this stays correct when the container clock drifts from the host's.
 */
export async function serverStep(request: APIRequestContext): Promise<number> {
  const response = await request.get(`${BACKEND_URL}/health/live`);
  const date = response.headers()["date"];
  if (!date) throw new Error("the backend sent no Date header");
  return Math.floor(Date.parse(date) / 1000 / STEP_SECONDS);
}
