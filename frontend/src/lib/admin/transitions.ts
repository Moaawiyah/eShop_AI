import type { AdminOrderDetail } from "@/lib/api/models";

type Target = AdminOrderDetail["allowed_transitions"][number];

export const NOTE_MAX = 200;

/** Statuses an administrator can request, with their wording. */
export const TRANSITION_ACTIONS: Readonly<
  Partial<
    Record<
      Target,
      { button: string; title: string; confirm: string; destructive: boolean }
    >
  >
> = {
  processing: {
    button: "Mark as processing",
    title: "Mark this order as processing?",
    confirm: "Mark as processing",
    destructive: false,
  },
  shipped: {
    button: "Mark as shipped",
    title: "Mark this order as shipped?",
    confirm: "Mark as shipped",
    destructive: false,
  },
  delivered: {
    button: "Mark as delivered",
    title: "Mark this order as delivered?",
    confirm: "Mark as delivered",
    destructive: false,
  },
  cancelled: {
    button: "Cancel order",
    title: "Cancel this order?",
    confirm: "Cancel order",
    destructive: true,
  },
};

/** Only what the API allows now (and the UI can request), in API order. */
export function offeredTransitions(
  allowed: readonly Target[],
): readonly Target[] {
  return allowed.filter((status) => TRANSITION_ACTIONS[status] !== undefined);
}
