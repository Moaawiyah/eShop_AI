import { ApiError } from "@/lib/api/errors";
import { actionError } from "@/lib/commerce/messages";

/** Fixed, safe messages per problem code (never the raw response). */
const MESSAGES: Readonly<Record<string, string>> = {
  last_administrator:
    "This is the last active administrator. Grant the role to another user first.",
  target_not_found: "No matching user was found.",
  permission_denied: "You do not have permission to do that.",
  not_authenticated: "Your session has ended. Sign in again.",
  stock_would_be_negative:
    "That would take stock below zero. Use a smaller quantity.",
  stock_limit_exceeded: "That would exceed the maximum stock level.",
  invalid_adjustment: "That adjustment is not valid for the chosen reason.",
  invalid_time_range: "The start date must not be after the end date.",
  invalid_transition:
    "This order has changed and that step is no longer allowed. Reload to see its current state.",
  order_not_found: "That order was not found.",
  customer_not_found: "That customer was not found.",
  cannot_disable_self: "You cannot disable your own account.",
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
