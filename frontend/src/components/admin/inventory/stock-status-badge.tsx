import {
  CircleAlertIcon,
  CircleCheckIcon,
  TriangleAlertIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { StockItem } from "@/lib/api/models";

/** Stock state as text plus an icon, so colour is never the only signal. */
export function StockStatusBadge({ status }: { status: StockItem["status"] }) {
  if (status === "out_of_stock") {
    return (
      <Badge className="bg-destructive/10 text-destructive dark:bg-destructive/20">
        <CircleAlertIcon aria-hidden="true" />
        Out of stock
      </Badge>
    );
  }
  if (status === "low_stock") {
    return (
      <Badge variant="warning">
        <TriangleAlertIcon aria-hidden="true" />
        Low stock
      </Badge>
    );
  }
  return (
    <Badge variant="success">
      <CircleCheckIcon aria-hidden="true" />
      In stock
    </Badge>
  );
}
