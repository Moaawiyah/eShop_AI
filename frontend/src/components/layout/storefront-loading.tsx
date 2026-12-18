import { Skeleton } from "@/components/ui/skeleton";

/**
 * Generic storefront loading state; the header and footer stay in place. The placeholder
 * reserves a full viewport of height: the streamed page replaces it, and without the reserved
 * height the footer, visible under a short skeleton, jumps out of the viewport (home page CLS
 * 0.196 on the mobile Lighthouse profile, SHOP-081; NFR-PERF-005 asks for 0.1 or less).
 */
export function StorefrontLoading() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="mx-auto min-h-dvh max-w-6xl space-y-4 px-4 py-16 sm:px-6"
    >
      <span className="sr-only">Loading</span>
      <Skeleton className="h-10 w-2/3" />
      <Skeleton className="h-5 w-1/2" />
      <Skeleton className="h-5 w-1/3" />
    </div>
  );
}
