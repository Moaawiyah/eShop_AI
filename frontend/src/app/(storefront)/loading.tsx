import { Skeleton } from "@/components/ui/skeleton";

/** Generic storefront loading state; the header and footer stay in place. */
export default function Loading() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="mx-auto max-w-6xl space-y-4 px-4 py-16 sm:px-6"
    >
      <span className="sr-only">Loading</span>
      <Skeleton className="h-10 w-2/3" />
      <Skeleton className="h-5 w-1/2" />
      <Skeleton className="h-5 w-1/3" />
    </div>
  );
}
