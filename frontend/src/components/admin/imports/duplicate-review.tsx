import Link from "next/link";

import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { Badge } from "@/components/ui/badge";
import { Pagination } from "@/components/catalog/listing/pagination";
import type { Loaded } from "@/lib/admin/load";
import type { DuplicateCandidate, DuplicateList } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { DecisionButtons } from "./decision-buttons";

const STATUS_LABELS: Readonly<Record<DuplicateCandidate["status"], string>> = {
  pending: "Needs a decision",
  confirmed_duplicate: "Duplicate (stays skipped)",
  not_duplicate: "Not a duplicate",
};

function Candidate({
  importId,
  candidate,
  canWrite,
}: {
  importId: number;
  candidate: DuplicateCandidate;
  canWrite: boolean;
}) {
  const titleId = `candidate-${candidate.id}`;
  const { incoming, existing } = candidate;
  return (
    <li className="space-y-3 rounded-2xl border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={titleId} className="font-semibold">
          Row {candidate.row}
        </h3>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>Similarity {Math.round(candidate.score * 100)}%</span>
          <Badge variant={candidate.status === "pending" ? "warning" : "muted"}>
            {STATUS_LABELS[candidate.status]}
          </Badge>
          {candidate.retried_by ? (
            <Link
              href={`/admin/imports/${candidate.retried_by}`}
              className="text-primary underline"
            >
              Retried in #{candidate.retried_by}
            </Link>
          ) : null}
        </div>
      </div>
      <div className="overflow-x-auto">
        <table
          aria-labelledby={titleId}
          className="w-full min-w-md text-left text-sm"
        >
          <thead className="border-b text-muted-foreground">
            <tr>
              <th scope="col" className="py-2 pr-4 font-medium">
                <span className="sr-only">Field</span>
              </th>
              <th scope="col" className="px-4 py-2 font-medium">
                Imported row
              </th>
              <th scope="col" className="px-4 py-2 font-medium">
                Existing product
              </th>
            </tr>
          </thead>
          <tbody className="divide-y align-top">
            <tr>
              <th scope="row" className="py-2 pr-4 font-medium">
                Title
              </th>
              <td className="px-4 py-2 break-words">{incoming.name}</td>
              <td className="px-4 py-2 break-words">{existing.name}</td>
            </tr>
            <tr>
              <th scope="row" className="py-2 pr-4 font-medium">
                Identifier
              </th>
              <td className="px-4 py-2 break-all">{incoming.external_id}</td>
              <td className="px-4 py-2 break-all">{existing.sku}</td>
            </tr>
            <tr>
              <th scope="row" className="py-2 pr-4 font-medium">
                Brand
              </th>
              <td className="px-4 py-2 break-words" colSpan={2}>
                {incoming.brand}
              </td>
            </tr>
            <tr>
              <th scope="row" className="py-2 pr-4 font-medium">
                Price
              </th>
              <td className="px-4 py-2">{formatUsd(incoming.price_cents)}</td>
              <td className="px-4 py-2">{formatUsd(existing.price_cents)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {canWrite ? (
        <DecisionButtons importId={importId} candidate={candidate} />
      ) : null}
    </li>
  );
}

/** Probable duplicates held by an import. Imported text is shown as plain text. */
export function DuplicateReview({
  importId,
  duplicates,
  canWrite,
  hrefFor,
}: {
  importId: number;
  duplicates: Loaded<DuplicateList>;
  canWrite: boolean;
  hrefFor: (page: number) => string;
}) {
  if (!duplicates.ok) {
    return (
      <LoadError
        message={duplicates.message}
        correlationId={duplicates.correlationId}
      />
    );
  }
  const { items, pending, pagination } = duplicates.data;
  if (items.length === 0 && pagination.total_items === 0) {
    return (
      <EmptyTable
        title="No probable duplicates"
        hint="No new row had a title similar to an existing product."
      />
    );
  }
  return (
    <div className="space-y-4">
      <p role="status" className="text-sm text-muted-foreground">
        {pending === 0
          ? "Every probable duplicate has a decision."
          : `${pending} waiting for a decision.`}{" "}
        Held rows are never merged or imported until you release them and retry
        the records.
      </p>
      <ul className="space-y-4" aria-label="Probable duplicates">
        {items.map((candidate) => (
          <Candidate
            key={candidate.id}
            importId={importId}
            candidate={candidate}
            canWrite={canWrite}
          />
        ))}
      </ul>
      <Pagination
        page={pagination.page}
        totalPages={pagination.total_pages}
        hrefFor={hrefFor}
      />
    </div>
  );
}
