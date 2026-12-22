"use client";

import { SIMULATED_PRICE_STOCK } from "@/lib/catalog/profile-text";
import { cn } from "@/lib/utils";

import { useIsRealworld } from "./profile-context";

/** Short visible label that prices, stock or an order are simulated; shown in `realworld` only. */
export function SimulatedNote({
  text = SIMULATED_PRICE_STOCK,
  className,
}: {
  text?: string;
  className?: string;
}) {
  if (!useIsRealworld()) return null;
  return (
    <p className={cn("text-xs text-muted-foreground", className)}>{text}</p>
  );
}
