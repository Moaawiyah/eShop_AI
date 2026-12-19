import { formatUsd } from "@/lib/format/money";
import { cn } from "@/lib/utils";

type PriceProps = {
  priceCents: number;
  listPriceCents: number | null;
  className?: string;
};

/** Whole percent below the list price, rounded down so a saving is never overstated. */
export function discountPercent(
  priceCents: number,
  listPriceCents: number | null,
): number | null {
  if (listPriceCents === null || listPriceCents <= priceCents) return null;
  return (
    Math.floor(((listPriceCents - priceCents) * 100) / listPriceCents) || null
  );
}

/** Current price; the list price is struck through only when it is higher. */
export function Price({ priceCents, listPriceCents, className }: PriceProps) {
  const discounted = listPriceCents !== null && listPriceCents > priceCents;
  return (
    <p className={cn("flex flex-wrap items-baseline gap-x-2", className)}>
      <span className="sr-only">Price:</span>
      <span className="text-lg font-semibold tabular-nums">
        {formatUsd(priceCents)}
      </span>
      {discounted ? (
        <>
          <span className="sr-only">Original price:</span>
          <del className="text-sm text-muted-foreground tabular-nums">
            {formatUsd(listPriceCents)}
          </del>
        </>
      ) : null}
    </p>
  );
}
