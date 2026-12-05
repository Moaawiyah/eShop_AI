import { Skeleton } from "@/components/ui/skeleton";

/** Two-column loading placeholder for cart, checkout and order pages. */
export function PageSkeleton() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="mx-auto max-w-6xl px-4 py-8 sm:px-6"
    >
      <span className="sr-only">Loading</span>
      <Skeleton className="mb-6 h-9 w-56" />
      <div className="grid gap-8 lg:grid-cols-[1fr_22rem]">
        <div className="space-y-4">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
        <Skeleton className="h-56 w-full" />
      </div>
    </div>
  );
}
