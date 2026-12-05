import { CircleAlertIcon, CircleCheckIcon, CircleXIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { Availability } from "@/lib/api/models";

const CONFIG = {
  in_stock: { label: "In stock", variant: "success", Icon: CircleCheckIcon },
  low_stock: { label: "Low stock", variant: "warning", Icon: CircleAlertIcon },
  out_of_stock: {
    label: "Out of stock",
    variant: "muted",
    Icon: CircleXIcon,
  },
} as const;

/** Availability category only (AC-029): text and icon, never colour alone. */
export function AvailabilityBadge({
  availability,
}: {
  availability: Availability;
}) {
  const { label, variant, Icon } = CONFIG[availability];
  return (
    <Badge variant={variant}>
      <Icon aria-hidden="true" />
      {label}
    </Badge>
  );
}
