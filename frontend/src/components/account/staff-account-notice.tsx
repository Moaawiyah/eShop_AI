import type { ReactNode } from "react";

import { EmptyState } from "@/components/cart/empty-state";
import { ApiError } from "@/lib/api/errors";

/** `standalone`: the page has no heading or width of its own. */
export function StaffAccountNotice({
  standalone = false,
}: {
  standalone?: boolean;
}) {
  const notice = (
    <EmptyState
      title="This is a staff account"
      headingLevel={standalone ? "h1" : "h2"}
      actionHref="/admin"
      actionLabel="Go to the admin area"
    >
      Shopping, orders, saved addresses and the wishlist need a customer
      account. To shop, sign out and use a customer account.
    </EmptyState>
  );
  if (!standalone) return notice;
  return <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">{notice}</div>;
}

/** Only the API's own refusal of back-office accounts (403). */
function isStaffRefusal(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === 403 &&
    error.code === "back_office_account"
  );
}

/**
 * Renders a customer-only page: `view` of what `read` returns, or the staff
 * notice when the server refuses the account. Every other failure is rethrown.
 */
export async function forCustomer<T>(
  read: () => Promise<T>,
  view: (data: T) => ReactNode,
  { standalone = false }: { standalone?: boolean } = {},
): Promise<ReactNode> {
  let data: T;
  try {
    data = await read();
  } catch (error) {
    if (!isStaffRefusal(error)) throw error;
    return <StaffAccountNotice standalone={standalone} />;
  }
  return view(data);
}
