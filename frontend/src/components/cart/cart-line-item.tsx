import { Trash2Icon } from "lucide-react";
import Link from "next/link";

import { AvailabilityBadge } from "@/components/catalog/availability-badge";
import { SimulatedNote } from "@/components/catalog/simulated-note";
import { ProductImage } from "@/components/catalog/product-image";
import { Button } from "@/components/ui/button";
import type { CartLine } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { CartNotices } from "./cart-notices";
import { QuantitySelect } from "./quantity-select";

type CartLineItemProps = {
  line: CartLine;
  busy: boolean;
  onQuantity: (line: CartLine, quantity: number) => void;
  onRemove: (line: CartLine) => void;
};

export function CartLineItem({
  line,
  busy,
  onQuantity,
  onRemove,
}: CartLineItemProps) {
  const { product } = line;
  return (
    <li className="flex gap-4 py-5">
      <div className="relative size-20 shrink-0 overflow-hidden rounded-xl bg-muted sm:size-24">
        <ProductImage image={product.image} sizes="96px" compact />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          {product.brand_name}
        </p>
        <Link
          href={`/p/${encodeURIComponent(product.slug)}`}
          className="font-medium break-words hover:underline"
        >
          {product.name}
        </Link>
        <p className="mt-1 text-sm text-muted-foreground tabular-nums">
          {formatUsd(product.unit_price_cents)} each
        </p>
        <SimulatedNote />
        <div className="mt-1">
          <AvailabilityBadge availability={product.availability} />
        </div>
        <CartNotices notices={line.notices} />
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <QuantitySelect
            id={`qty-${product.product_id}`}
            label={`Quantity of ${product.name}`}
            value={line.quantity}
            disabled={busy}
            onChange={(quantity) => onQuantity(line, quantity)}
          />
          <Button
            type="button"
            variant="ghost"
            size="lg"
            disabled={busy}
            onClick={() => onRemove(line)}
          >
            <Trash2Icon aria-hidden="true" />
            Remove <span className="sr-only">{product.name} from cart</span>
          </Button>
        </div>
      </div>
      <p className="text-right font-semibold tabular-nums">
        <span className="sr-only">Line total: </span>
        {formatUsd(line.line_total_cents)}
      </p>
    </li>
  );
}
