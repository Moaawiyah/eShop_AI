"use client";

import { pluralize } from "@/lib/format/plural";
import { StarIcon } from "lucide-react";

import type { ProductSummary } from "@/lib/api/models";
import { cn } from "@/lib/utils";

import { useIsRealworld } from "./profile-context";

type RatingSummaryProps = {
  rating: ProductSummary["rating"];
  className?: string;
};

export function Stars({ value }: { value: number }) {
  return (
    <span className="flex" aria-hidden="true">
      {[1, 2, 3, 4, 5].map((star) => (
        <StarIcon
          key={star}
          className={cn(
            "size-4",
            value >= star - 0.25
              ? "fill-primary text-primary"
              : "text-muted-foreground/50",
          )}
        />
      ))}
    </span>
  );
}

/** Stars plus text, so the rating never relies on colour or shape alone. */
export function RatingSummary({ rating, className }: RatingSummaryProps) {
  // The realworld profile has no ratings: no stars and no "No reviews yet".
  if (useIsRealworld()) return null;
  if (rating.average === null || rating.count === 0) {
    return (
      <p className={cn("text-sm text-muted-foreground", className)}>
        No reviews yet
      </p>
    );
  }
  const noun = pluralize(rating.count, "review");
  return (
    <p className={cn("flex items-center gap-2 text-sm", className)}>
      <Stars value={rating.average} />
      <span className="sr-only">
        Rated {rating.average.toFixed(1)} out of 5 from {rating.count} {noun}
      </span>
      <span aria-hidden="true" className="text-muted-foreground">
        {rating.average.toFixed(1)} ({rating.count})
      </span>
    </p>
  );
}
