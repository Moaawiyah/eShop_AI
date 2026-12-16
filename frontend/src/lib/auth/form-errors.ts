import { ApiError } from "@/lib/api/errors";

export type FormContext =
  | "sign-in"
  | "register"
  | "change-password"
  | "forgot-password"
  | "reset-password"
  /** The second sign-in step: a TOTP or recovery code. */
  | "mfa"
  /** Signed-in commerce forms: checkout, addresses and profile. */
  | "account";

export type FormFailure = {
  /** `unauthenticated`: the session ended (change password); the UI redirects. */
  kind: "validation" | "unauthenticated" | "general";
  summary: string;
  /** Field name to message; names match the form's input names. */
  fields: Readonly<Record<string, string>>;
};

export const GENERIC_ERROR = "Something went wrong. Please try again.";
export const UNAVAILABLE_ERROR =
  "The service is temporarily unavailable. Please try again in a moment.";
const FIELD_SUMMARY = "Please correct the highlighted fields.";

const CODE_MESSAGES: Readonly<Record<string, string>> = {
  missing: "This field is required.",
  string_too_short: "This value is too short.",
  string_too_long: "This value is too long.",
  value_error: "This value is not valid.",
};

const POLICY_FIELD: Readonly<Record<FormContext, string>> = {
  "sign-in": "password",
  register: "password",
  "change-password": "new_password",
  "forgot-password": "email",
  "reset-password": "new_password",
  mfa: "code",
  account: "password",
};

/** "30 seconds", "2 minutes": the wait shown for a rate-limit response. */
export function formatWait(seconds: number): string {
  if (seconds < 60) {
    const whole = Math.max(1, Math.ceil(seconds));
    return `${whole} second${whole === 1 ? "" : "s"}`;
  }
  const minutes = Math.ceil(seconds / 60);
  return `${minutes} minute${minutes === 1 ? "" : "s"}`;
}

function fieldName(field: string): string {
  return field
    .replace(/^(body|query)\./, "")
    .replace(/^shipping_address\./, "");
}

function validationFields(error: ApiError): Record<string, string> {
  const fields: Record<string, string> = {};
  for (const { field, code } of error.fieldErrors) {
    const name = fieldName(field);
    fields[name] ??= CODE_MESSAGES[code] ?? "This value is not valid.";
  }
  return fields;
}

function general(summary: string): FormFailure {
  return { kind: "general", summary, fields: {} };
}

/**
 * Maps an API failure to what the form shows. Messages are fixed strings (the
 * server's `detail` is used only for the password policy); the sign-in 401 is
 * deliberately generic so it never reveals whether an account exists.
 */
export function describeFormError(
  error: unknown,
  context: FormContext,
): FormFailure {
  if (!(error instanceof ApiError)) return general(GENERIC_ERROR);

  if (error.status === 422 && error.code === "password_policy") {
    return {
      kind: "validation",
      summary: FIELD_SUMMARY,
      fields: { [POLICY_FIELD[context]]: error.detail },
    };
  }
  if (error.status === 422) {
    const fields = validationFields(error);
    return Object.keys(fields).length > 0
      ? { kind: "validation", summary: FIELD_SUMMARY, fields }
      : general("Please check the details you entered and try again.");
  }
  if (error.status === 400 && error.code === "invalid_current_password") {
    return {
      kind: "validation",
      summary: FIELD_SUMMARY,
      fields: { current_password: "The current password is incorrect." },
    };
  }
  if (error.status === 400 && error.code === "invalid_reset_token") {
    return general(
      "This reset link is invalid or has expired. Request a new one.",
    );
  }
  if (error.status === 401 && error.code === "mfa_challenge_expired") {
    return {
      kind: "unauthenticated",
      summary: "Your sign-in expired. Enter your email and password again.",
      fields: {},
    };
  }
  if (error.status === 401 && context === "mfa") {
    return general("That code is incorrect or has already been used.");
  }
  if (error.status === 401) {
    if (context === "sign-in")
      return general("Email or password is incorrect.");
    return {
      kind: "unauthenticated",
      summary: "Your session has ended. Sign in to continue.",
      fields: {},
    };
  }
  if (error.status === 403 && error.code === "csrf_failed") {
    return general("Your session expired. Reload the page and try again.");
  }
  if (error.status === 429) {
    const wait =
      error.retryAfterSeconds === null
        ? "later"
        : `in ${formatWait(error.retryAfterSeconds)}`;
    return general(`Too many attempts. Please try again ${wait}.`);
  }
  if (error.status === 0 || error.status >= 500) {
    return general(UNAVAILABLE_ERROR);
  }
  return general(GENERIC_ERROR);
}
