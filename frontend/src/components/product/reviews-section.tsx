import { Badge } from "@/components/ui/badge";
import { Stars } from "@/components/catalog/rating-summary";
import type { Review } from "@/lib/api/models";

function formatDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString("en-US", {
        year: "numeric",
        month: "long",
        day: "numeric",
        timeZone: "UTC",
      });
}

/** Reviews are rendered as text only; demo reviews are always labelled. */
export function ReviewsSection({ reviews }: { reviews: readonly Review[] }) {
  if (reviews.length === 0) {
    return <p className="text-muted-foreground">No reviews yet.</p>;
  }
  return (
    <ul className="space-y-4">
      {reviews.map((review, index) => (
        <li
          key={`${review.created_at}-${index}`}
          className="rounded-2xl border bg-card p-5"
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Stars value={review.rating} />
            <span className="sr-only">Rated {review.rating} out of 5</span>
            <h3 className="font-medium">{review.title}</h3>
            {review.is_demo ? (
              <Badge variant="outline">Demo review — synthetic data</Badge>
            ) : null}
          </div>
          <p className="mt-2 text-sm text-pretty">{review.body}</p>
          <p className="mt-3 text-xs text-muted-foreground">
            {review.author_display_name}
            {formatDate(review.created_at)
              ? ` · ${formatDate(review.created_at)}`
              : ""}
          </p>
        </li>
      ))}
    </ul>
  );
}
