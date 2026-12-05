import type { OrderStatus } from "@/lib/api/models";

type Variant = "success" | "warning" | "muted" | "secondary";

export const ORDER_STATUS: Readonly<
  Record<OrderStatus, { label: string; variant: Variant }>
> = {
  pending_payment: { label: "Pending payment", variant: "warning" },
  paid: { label: "Paid", variant: "success" },
  payment_failed: { label: "Payment failed", variant: "warning" },
  processing: { label: "Processing", variant: "secondary" },
  shipped: { label: "Shipped", variant: "secondary" },
  delivered: { label: "Delivered", variant: "success" },
  cancelled: { label: "Cancelled", variant: "muted" },
  refunded: { label: "Refunded", variant: "muted" },
};

const DATE_TIME = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "UTC",
});
const DATE = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeZone: "UTC",
});

/** Fixed UTC formatting so server and browser render the same text. */
export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? "Unknown date"
    : `${DATE_TIME.format(date)} UTC`;
}

export function formatDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "Unknown date" : DATE.format(date);
}
