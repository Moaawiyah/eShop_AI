import { ApiError } from "@/lib/api/errors";
import { actionError } from "@/lib/commerce/messages";

/** Fixed, safe messages per problem code (never the raw response). */
const MESSAGES: Readonly<Record<string, string>> = {
  last_administrator:
    "This is the last active administrator. Grant the role to another user first.",
  target_not_found: "No matching user was found.",
  permission_denied: "You do not have permission to do that.",
  not_authenticated: "Your session has ended. Sign in again.",
  csrf_failed: "Your session expired. Reload the page and try again.",
};

export function adminErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const known = MESSAGES[error.code];
    if (known) return known;
    if (error.status === 401) return "Your session has ended. Sign in again.";
    if (error.status === 403) return "You do not have permission to do that.";
  }
  return actionError(error);
}
