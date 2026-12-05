/**
 * Always-mounted live regions: the status is announced politely, an error
 * assertively. Both stay in the DOM so screen readers pick up later changes.
 */
export function CartStatus({
  status,
  error,
}: {
  status: string | null;
  error: string | null;
}) {
  return (
    <>
      <p role="status" aria-live="polite" className="sr-only">
        {status}
      </p>
      <div role="alert">
        {error ? (
          <p className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm font-medium text-destructive">
            {error}
          </p>
        ) : null}
      </div>
    </>
  );
}
