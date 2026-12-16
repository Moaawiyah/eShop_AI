import { ApiError } from "@/lib/api/errors";
import { actionError } from "@/lib/commerce/messages";

/** Fixed, safe messages per problem code (never the raw response). */
const MESSAGES: Readonly<Record<string, string>> = {
  last_administrator:
    "This is the last active administrator. Grant the role to another user first.",
  target_not_found: "No matching user was found.",
  stale_record:
    "This record changed since you opened it. Reload to see the latest version, then re-apply your edit.",
  slug_taken: "That slug is already used. Choose another.",
  sku_taken: "That SKU is already used. Choose another.",
  invalid_status_transition: "That status change is not allowed from here.",
  activation_blocked:
    "This product cannot be activated yet. It needs an active category, a positive price, at least one image and all required specifications.",
  category_cycle: "A category cannot be moved under itself or its descendants.",
  category_depth_exceeded: "The category tree would become too deep.",
  category_archived: "That category is archived. Restore it or pick another.",
  category_has_active_products:
    "This category still has active products. Move or archive them first.",
  category_has_active_children:
    "This category still has active subcategories. Archive them first.",
  attribute_in_use:
    "An attribute you removed or changed is used by products. Update those products first.",
  schema_conflict:
    "An attribute key clashes with one on a parent or sub-category.",
  invalid_catalog_data:
    "Some values are invalid. Check the fields and try again.",
  product_not_found: "This product no longer exists.",
  category_not_found: "This category no longer exists.",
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
  import_file_too_large:
    "That file is larger than the upload limit (10 MB). Split it and try again.",
  import_file_type_unsupported:
    "Upload a .csv or .json file that contains text in that format.",
  invalid_import_file:
    "The file could not be read as CSV or JSON. Check its structure.",
  invalid_import_request:
    "The source name must be 2 to 40 characters (a-z, 0-9, - or _) and not a reserved name.",
  import_not_found:
    "That import or upload no longer exists. Upload the file again.",
  import_not_retryable:
    "Only a failed or partially succeeded import can be retried.",
  import_not_finished:
    "The import is still queued or running. Review it once it has finished.",
  nothing_to_retry:
    "No failed or released records are left to retry for this import.",
  duplicate_decision_locked:
    "A retry already took over this record, so its decision can no longer change.",
  job_not_found: "That job no longer exists.",
  job_not_retryable:
    "Only a failed or partially succeeded job that was not discarded can be retried. Reload to see its current state.",
  job_not_discardable:
    "Only a job in the dead-letter queue can be discarded. Reload to see its current state.",
  csrf_failed: "Your session expired. Reload the page and try again.",
};

/** The record was changed by someone else (409 `stale_record`). */
export function isStaleRecord(error: unknown): boolean {
  return error instanceof ApiError && error.code === "stale_record";
}

export function adminErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const known = MESSAGES[error.code];
    if (known) return known;
    if (error.status === 401) return "Your session has ended. Sign in again.";
    if (error.status === 403) return "You do not have permission to do that.";
  }
  return actionError(error);
}
