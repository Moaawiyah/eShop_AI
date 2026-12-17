import { appendFileSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";

/**
 * Secrets of the run for the log leakage scan (SHOP-082, AC-036). When `E2E_SECRETS_FILE` is set
 * (CI and docs/DEVELOPMENT.md), every password, e-mail address, session cookie, CSRF token and reset
 * token the suite creates or receives is appended there, one `label<TAB>value` per line, so that
 * `scripts/log_leak_scan.py` can look for them in the stack's logs. The file stays outside the
 * uploaded artifacts. Without the variable this does nothing.
 */
const file = process.env.E2E_SECRETS_FILE;
// The directory may not exist yet (a fresh CI runner): create it once, private to this user.
if (file) mkdirSync(dirname(file), { recursive: true, mode: 0o700 });

export function recordSecret(label: string, value: string | undefined): void {
  if (!file || !value || value.length < 8 || /[\t\n]/.test(value)) return;
  appendFileSync(file, `${label}\t${value}\n`, { mode: 0o600 });
}

export function recordCookies(
  cookies: { name: string; value: string }[],
): void {
  for (const cookie of cookies)
    recordSecret(`cookie:${cookie.name}`, cookie.value);
}
