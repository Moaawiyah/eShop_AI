/**
 * The live region is always mounted so assistive technology announces the
 * message when it appears; the message itself can take focus.
 */
export function ErrorSummary({ message }: { message: string | null }) {
  return (
    <div aria-live="assertive" aria-atomic="true">
      {message ? (
        <p
          data-error-summary=""
          tabIndex={-1}
          className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm font-medium text-destructive outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {message}
        </p>
      ) : null}
    </div>
  );
}
