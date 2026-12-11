/** Error state for an admin read: a fixed message and the correlation ID. */
export function LoadError({
  message,
  correlationId,
}: {
  message: string;
  correlationId: string | null;
}) {
  return (
    <div
      role="alert"
      className="rounded-2xl border border-destructive/40 bg-destructive/5 p-5"
    >
      <h2 className="font-semibold text-destructive">
        Could not load this data
      </h2>
      <p className="mt-1 text-sm">{message}</p>
      {correlationId ? (
        <p className="mt-2 text-xs text-muted-foreground">
          Reference: <span className="font-mono">{correlationId}</span>
        </p>
      ) : null}
    </div>
  );
}

/** Empty state for an admin table. */
export function EmptyTable({ title, hint }: { title: string; hint: string }) {
  return (
    <div className="rounded-2xl border border-dashed bg-card px-6 py-12 text-center">
      <h2 className="text-lg font-semibold">{title}</h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
        {hint}
      </p>
    </div>
  );
}
