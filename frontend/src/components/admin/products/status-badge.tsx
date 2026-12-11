import { Badge } from "@/components/ui/badge";
import type { ProductStatus } from "@/lib/admin/product-query";

const VARIANT = {
  draft: "warning",
  active: "success",
  archived: "muted",
} as const;

const LABEL: Record<ProductStatus, string> = {
  draft: "Draft",
  active: "Active",
  archived: "Archived",
};

/** Status as text plus colour (never colour alone). */
export function StatusBadge({ status }: { status: ProductStatus }) {
  return <Badge variant={VARIANT[status]}>{LABEL[status]}</Badge>;
}
