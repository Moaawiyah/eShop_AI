/** Shown while a reply is pending; the text is announced, the dots are decoration. */
export function TypingIndicator() {
  return (
    <div
      role="status"
      className="flex w-fit items-center gap-2 rounded-2xl bg-muted px-4 py-3 text-sm text-muted-foreground"
    >
      <span className="flex gap-1" aria-hidden="true">
        {[0, 1, 2].map((dot) => (
          <span
            key={dot}
            className="size-1.5 rounded-full bg-current motion-safe:animate-pulse"
            style={{ animationDelay: `${dot * 200}ms` }}
          />
        ))}
      </span>
      The assistant is typing…
    </div>
  );
}
