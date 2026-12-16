import {
  CircleAlertIcon,
  CircleCheckIcon,
  ClockIcon,
  LoaderIcon,
  TriangleAlertIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { IMPORT_STATUS_LABELS } from "@/lib/admin/imports-query";
import type { ImportStatus } from "@/lib/api/models";

/** Job state as text plus an icon, so colour is never the only signal. */
export function ImportStatusBadge({ status }: { status: ImportStatus }) {
  const label = IMPORT_STATUS_LABELS[status];
  switch (status) {
    case "succeeded":
      return (
        <Badge variant="success">
          <CircleCheckIcon aria-hidden="true" />
          {label}
        </Badge>
      );
    case "partially_succeeded":
      return (
        <Badge variant="warning">
          <TriangleAlertIcon aria-hidden="true" />
          {label}
        </Badge>
      );
    case "failed":
      return (
        <Badge className="bg-destructive/10 text-destructive dark:bg-destructive/20">
          <CircleAlertIcon aria-hidden="true" />
          {label}
        </Badge>
      );
    case "running":
      return (
        <Badge variant="secondary">
          <LoaderIcon aria-hidden="true" />
          {label}
        </Badge>
      );
    default:
      return (
        <Badge variant="muted">
          <ClockIcon aria-hidden="true" />
          {label}
        </Badge>
      );
  }
}
