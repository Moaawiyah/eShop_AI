import { ApiError } from "@/lib/api/errors";
import { describeFormError, type FormFailure } from "@/lib/auth/form-errors";

export const MAX_QUANTITY = 10;

/** Customer-safe messages per problem code. They never contain stock counts. */
const CODE_MESSAGES: Readonly<Record<string, string>> = {
  insufficient_stock:
    "That quantity is not available right now. Try a lower quantity.",
  invalid_quantity: `Choose a quantity between 1 and ${MAX_QUANTITY}.`,
  product_not_found: "This product is no longer available.",
  wishlist_full: "Your wishlist is full. Remove an item to add another.",
  cart_changed:
    "Your cart changed since you last viewed it. Review the updated items and totals, then place your order again.",
  out_of_stock:
    "Some items are no longer available in the quantity you chose. Review your cart.",
  cart_empty: "Your cart is empty.",
  idempotency_key_reused:
    "This order attempt could not be repeated. Review your details and try again.",
  address_limit_reached:
    "You can save up to 10 addresses. Delete one to add another.",
  address_not_found: "That address no longer exists.",
  order_not_found: "That order could not be found.",
  invalid_transition: "This order can no longer be cancelled.",
  back_office_account:
    "This is a staff account. To shop, sign out and use a customer account.",
};

export function commerceMessage(error: unknown): string | null {
  return error instanceof ApiError ? (CODE_MESSAGES[error.code] ?? null) : null;
}

/** Problem code of a failed call, or null when it was not an API problem. */
export function errorCode(error: unknown): string | null {
  return error instanceof ApiError ? error.code : null;
}

/** What a commerce form shows for a failed call (fixed, safe strings). */
export function describeCommerceError(error: unknown): FormFailure {
  const message = commerceMessage(error);
  if (message) return { kind: "general", summary: message, fields: {} };
  return describeFormError(error, "account");
}

const CART_NOT_SAVED =
  "Your cart changed, so that change was not saved. Check your cart and try again.";

/**
 * Message for a failed cart change. `cart_changed` here means the server saved
 * nothing (for example, a guest cart taken over by a sign-in in another tab);
 * the caller then refreshes the cart.
 */
export function cartActionError(error: unknown): string {
  return errorCode(error) === "cart_changed"
    ? CART_NOT_SAVED
    : actionError(error);
}

/** One-line message for non-form actions (cart, wishlist, cancel). */
export function actionError(error: unknown): string {
  return describeCommerceError(error).summary;
}
