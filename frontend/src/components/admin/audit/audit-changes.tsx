function asText(value: unknown): string {
  if (value === undefined) return "(not set)";
  if (typeof value === "string") return value;
  return JSON.stringify(value) ?? String(value);
}

type Change = { before?: unknown; after?: unknown };

function toChange(value: unknown): Change {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Change)
    : { after: value };
}

/**
 * Before/after values of one event. Everything is rendered as text by React
 * (never as HTML); values are server-redacted for secrets.
 */
export function AuditChanges({
  changes,
}: {
  changes: Record<string, unknown>;
}) {
  const fields = Object.entries(changes);
  if (fields.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">No recorded changes.</p>
    );
  }
  return (
    <dl className="grid gap-3 text-sm sm:grid-cols-[auto_1fr_1fr]">
      {fields.map(([field, raw]) => {
        const change = toChange(raw);
        return (
          <div key={field} className="contents">
            <dt className="font-mono font-medium break-all">{field}</dt>
            <dd className="break-words">
              <span className="text-muted-foreground">Before: </span>
              <span className="font-mono whitespace-pre-wrap">
                {asText(change.before)}
              </span>
            </dd>
            <dd className="break-words">
              <span className="text-muted-foreground">After: </span>
              <span className="font-mono whitespace-pre-wrap">
                {asText(change.after)}
              </span>
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
