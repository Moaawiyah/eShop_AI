import { Skeleton } from "@/components/ui/skeleton";

/** Suspense fallback shared by the admin pages. */
export function AdminLoading() {
  return (
    <div role="status">
      <span className="sr-only">Loading</span>
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
