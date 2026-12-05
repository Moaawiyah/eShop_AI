import { Skeleton } from "@/components/ui/skeleton";

/** Loading placeholder for a form while the session or `next` is resolved. */
export function FormSkeleton({ fields = 2 }: { fields?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-5">
      {Array.from({ length: fields }, (_, index) => (
        <Skeleton key={index} className="h-10 w-full" />
      ))}
      <Skeleton className="h-9 w-full" />
    </div>
  );
}
