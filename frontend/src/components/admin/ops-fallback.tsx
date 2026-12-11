import { Skeleton } from "@/components/ui/skeleton";

/** Suspense fallback for the inventory, orders and customers pages. */
export function OpsFallback() {
  return (
    <div role="status">
      <span className="sr-only">Loading</span>
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
