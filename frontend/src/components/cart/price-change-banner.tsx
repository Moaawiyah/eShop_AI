import { Button } from "@/components/ui/button";
import type { Cart } from "@/lib/api/models";

export function hasPriceChange(cart: Cart): boolean {
  return cart.lines.some((line) =>
    line.notices.some((notice) => notice.code === "price_changed"),
  );
}

/** Shown while any line has an unacknowledged price change. */
export function PriceChangeBanner({
  cart,
  busy,
  onAccept,
}: {
  cart: Cart;
  busy: boolean;
  onAccept: () => void;
}) {
  if (!hasPriceChange(cart)) return null;
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border bg-accent/40 p-3 text-sm">
      <p className="flex-1 font-medium">
        Some prices changed since you added these items.
      </p>
      <Button type="button" size="lg" disabled={busy} onClick={onAccept}>
        Accept updated prices
      </Button>
    </div>
  );
}
