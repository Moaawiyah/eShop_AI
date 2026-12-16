import { TableHead, TableRegion } from "@/components/admin/data-table";
import type { ImportDryRun, ImportRowIssue } from "@/lib/api/models";

const KIND_LABELS: Readonly<Record<ImportRowIssue["kind"], string>> = {
  invalid: "Invalid",
  duplicate: "Duplicate",
  conflict: "Conflict",
};

/** Row number as shown to people: 0 is the file itself. */
export function rowLabel(row: number): string {
  return row === 0 ? "File" : String(row);
}

/** Row problems and duplicates as plain text (imported content is never HTML). */
export function IssuesTable({
  issues,
  label,
}: {
  issues: readonly (ImportRowIssue & { id?: number })[];
  label: string;
}) {
  return (
    <TableRegion label={label}>
      <TableHead columns={["Row", "Type", "Field", "Reason"]} />
      <tbody className="divide-y align-top">
        {issues.map((issue, index) => (
          <tr key={issue.id ?? `${issue.row}-${issue.field}-${index}`}>
            <td className="px-4 py-3 whitespace-nowrap">
              {rowLabel(issue.row)}
            </td>
            <td className="px-4 py-3 whitespace-nowrap">
              {KIND_LABELS[issue.kind]}
            </td>
            <td className="px-4 py-3 font-mono break-all">
              {issue.field ?? "–"}
            </td>
            <td className="px-4 py-3 break-words">{issue.reason}</td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}

function Figure({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-xl border bg-card p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-xl font-semibold">{value}</dd>
    </div>
  );
}

/** Result of a dry run: nothing has been written yet. */
export function DryRunReport({ report }: { report: ImportDryRun }) {
  const { summary } = report;
  return (
    <section aria-labelledby="dry-run-title" className="space-y-4">
      <h2 id="dry-run-title" className="text-lg font-semibold">
        Check result for {report.filename}
      </h2>
      <p className="text-sm text-muted-foreground">
        Nothing has been imported yet. Source: {report.source}.
      </p>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
        <Figure label="Rows" value={summary.total_rows} />
        <Figure label="Would create" value={summary.would_create} />
        <Figure label="Would update" value={summary.would_update} />
        <Figure label="Unchanged" value={summary.would_skip} />
        <Figure label="Duplicates" value={summary.duplicate_rows} />
        <Figure label="Invalid" value={summary.invalid_rows} />
        <Figure
          label="Held for review"
          value={summary.probable_duplicate_rows}
        />
      </dl>
      {report.probable_duplicates.length > 0 ? (
        <section aria-labelledby="probable-title" className="space-y-2">
          <h3 id="probable-title" className="font-semibold">
            Probable duplicates
          </h3>
          <p className="text-sm text-muted-foreground">
            These new rows look like existing products. An import holds them for
            your review; nothing is merged automatically.
          </p>
          <TableRegion label="Rows held for review">
            <TableHead
              columns={["Row", "Imported title", "Existing product", "Match"]}
            />
            <tbody className="divide-y align-top">
              {report.probable_duplicates.map((item) => (
                <tr key={item.row}>
                  <td className="px-4 py-3 whitespace-nowrap">{item.row}</td>
                  <td className="px-4 py-3 break-words">{item.name}</td>
                  <td className="px-4 py-3 break-words">
                    {item.candidate_name}{" "}
                    <span className="font-mono">({item.candidate_sku})</span>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {Math.round(item.score * 100)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </TableRegion>
        </section>
      ) : null}
      {report.unknown_columns.length > 0 ? (
        <p role="note" className="text-sm">
          Ignored columns: {report.unknown_columns.join(", ")}.
        </p>
      ) : null}
      {report.issues.length > 0 ? (
        <>
          <IssuesTable
            issues={report.issues}
            label="Rows with problems and duplicates"
          />
          {report.issues_truncated ? (
            <p role="note" className="text-sm text-muted-foreground">
              Only the first {report.issues.length} problems are listed; the
              counts above are complete.
            </p>
          ) : null}
        </>
      ) : (
        <p role="status" className="text-sm font-medium">
          No problems found.
        </p>
      )}
    </section>
  );
}
