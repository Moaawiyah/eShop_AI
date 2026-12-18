import { pluralize } from "@/lib/format/plural";
import { EmptyTable, LoadError } from "@/components/admin/load-error";
import { TableHead, TableRegion } from "@/components/admin/data-table";
import { Badge } from "@/components/ui/badge";
import type { Loaded } from "@/lib/admin/load";
import type { PriceSyncRuns } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

/** The latest sync runs, with the threshold, schedule state and the simulated label. */
export function RunsSummary({ result }: { result: Loaded<PriceSyncRuns> }) {
  if (!result.ok) {
    return (
      <LoadError
        message={result.message}
        correlationId={result.correlationId}
      />
    );
  }
  const { items, pending_approvals, threshold_percent, schedule_enabled } =
    result.data;
  const latest = items[0];
  return (
    <section aria-labelledby="runs-title">
      <h2 id="runs-title" className="mb-2 text-lg font-semibold">
        Latest runs
      </h2>
      <p className="mb-4 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        <Badge variant="warning">Simulated prices</Badge>
        <span>
          Changes above {threshold_percent}% are held. The schedule is{" "}
          {schedule_enabled ? "on" : "off"}. {pending_approvals} held{" "}
          {pluralize(pending_approvals, "change")} waiting.
        </span>
      </p>
      {latest === undefined ? (
        <EmptyTable
          title="No sync has run yet"
          hint="Use Run sync now to start one with the price simulator."
        />
      ) : (
        <TableRegion label="Price sync runs, newest first">
          <TableHead
            columns={[
              "Run",
              "Slot (UTC)",
              "Trigger",
              "Checked",
              "Applied",
              "Held",
              "Unchanged",
            ]}
          />
          <tbody className="divide-y">
            {items.map((run) => (
              <tr key={run.id}>
                <td className="px-4 py-3">#{run.id}</td>
                <td className="px-4 py-3 whitespace-nowrap">
                  <time dateTime={run.slot_start}>
                    {formatDateTime(run.slot_start)}
                  </time>
                </td>
                <td className="px-4 py-3 capitalize">{run.trigger}</td>
                <td className="px-4 py-3">{run.examined}</td>
                <td className="px-4 py-3">{run.applied}</td>
                <td className="px-4 py-3">{run.held}</td>
                <td className="px-4 py-3">{run.unchanged}</td>
              </tr>
            ))}
          </tbody>
        </TableRegion>
      )}
    </section>
  );
}
