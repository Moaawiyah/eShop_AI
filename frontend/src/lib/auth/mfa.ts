import { ApiError } from "@/lib/api/errors";

/** The server wants a recent password or code check before this change. */
export function isReauthRequired(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === 403 &&
    error.code === "reauthentication_required"
  );
}

const MESSAGES: Readonly<Record<string, string>> = {
  invalid_mfa_code: "That code is incorrect or has already been used.",
  invalid_current_password: "That password is incorrect.",
  mfa_already_enabled: "Two-factor authentication is already enabled.",
  mfa_not_enabled: "Two-factor authentication is not enabled.",
  mfa_enrollment_not_started: "Start the setup again to get a new key.",
  mfa_not_configured:
    "Two-factor authentication is not available on this server.",
  reauthentication_required: "Confirm your password to continue.",
};

/** Fixed, safe message for a failed MFA call (never the raw response). */
export function mfaMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const known = MESSAGES[error.code];
    if (known) return known;
    if (error.status === 429) {
      return "Too many attempts. Wait a moment and try again.";
    }
  }
  return "Something went wrong. Please try again.";
}

/** A 6-digit code or a recovery code, trimmed; recovery codes keep their dashes. */
export function cleanCode(value: string): string {
  return value.trim().replace(/\s+/g, " ");
}
