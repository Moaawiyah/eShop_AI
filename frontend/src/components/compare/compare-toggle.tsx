"use client";

import { CheckIcon, PlusIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { CompareItem } from "@/lib/compare/rules";
import { cn } from "@/lib/utils";

import { useCompare } from "./compare-provider";

type CompareToggleProps = { item: CompareItem; className?: string };

/** "Add to compare" toggle; a rejected add is announced by the tray. */
export function CompareToggle({ item, className }: CompareToggleProps) {
  const { isSelected, toggle } = useCompare();
  const selected = isSelected(item.slug);
  return (
    <Button
      type="button"
      variant={selected ? "secondary" : "outline"}
      size="sm"
      // The name stays constant; aria-pressed carries the state.
      aria-label={`Compare ${item.name}`}
      aria-pressed={selected}
      onClick={() => toggle(item)}
      className={cn("relative z-10 h-8", className)}
    >
      {selected ? (
        <CheckIcon aria-hidden="true" />
      ) : (
        <PlusIcon aria-hidden="true" />
      )}
      {selected ? "Added to compare" : "Add to compare"}
    </Button>
  );
}
