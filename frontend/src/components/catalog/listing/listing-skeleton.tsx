import { Skeleton } from "@/components/ui/skeleton";

/** Loading state shared by the category and search routes. */
export function ListingSkeleton() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="mx-auto max-w-6xl px-4 py-8 sm:px-6"
    >
      <span className="sr-only">Loading products</span>
      <Skeleton className="h-4 w-56" />
      <Skeleton className="mt-6 h-9 w-72" />
      <div className="mt-8 grid gap-8 lg:grid-cols-[16rem_1fr]">
        <div className="hidden space-y-4 lg:block">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-24 w-full" />
          ))}
        </div>
        <ul className="grid grid-cols-2 gap-3 sm:gap-5 lg:grid-cols-3">
          {Array.from({ length: 6 }, (_, i) => (
            <li key={i}>
              <Skeleton className="aspect-[3/4] w-full" />
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
