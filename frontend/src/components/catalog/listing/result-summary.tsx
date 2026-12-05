import type { Pagination } from "@/lib/api/models";

const count = (value: number) => value.toLocaleString("en-US");

/**
 * Result count line. When the API caps a keyword search the total is not
 * exact, so it is never presented as one.
 */
export function resultSummaryText(pagination: Pagination): string {
  const { total_items: total, total_items_capped: capped } = pagination;
  if (capped) return `Showing the ${count(total)} most relevant results`;
  if (total === 0) return "0 products";
  const first = (pagination.page - 1) * pagination.page_size + 1;
  const last = Math.min(pagination.page * pagination.page_size, total);
  return total === 1
    ? "1 product"
    : `${count(total)} products · showing ${count(first)}–${count(last)}`;
}

export function ResultSummary({ pagination }: { pagination: Pagination }) {
  return (
    <p
      role="status"
      aria-live="polite"
      className="text-sm text-muted-foreground"
    >
      {resultSummaryText(pagination)}
      {pagination.total_items_capped ? (
        <span className="block text-xs">
          Add keywords or filters to narrow the results.
        </span>
      ) : null}
    </p>
  );
}
