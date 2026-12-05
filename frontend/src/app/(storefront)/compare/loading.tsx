import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="mx-auto max-w-6xl px-4 py-8 sm:px-6"
    >
      <span className="sr-only">Loading comparison</span>
      <Skeleton className="mb-8 h-9 w-72" />
      <Skeleton className="h-96 w-full" />
    </div>
  );
}
