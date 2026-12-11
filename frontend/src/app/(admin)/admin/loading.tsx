import { Skeleton } from "@/components/ui/skeleton";

/** Loading state inside the admin shell. */
export default function AdminLoading() {
  return (
    <div role="status" aria-live="polite">
      <span className="sr-only">Loading</span>
      <Skeleton className="mb-6 h-9 w-56" />
      <Skeleton className="h-40 w-full" />
    </div>
  );
}
