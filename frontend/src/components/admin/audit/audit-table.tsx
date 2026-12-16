import { EmptyTable } from "@/components/admin/load-error";
import type { AuditEvent } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

import { AuditChanges } from "./audit-changes";

function actorText(event: AuditEvent): string {
  return event.actor
    ? `${event.actor.display_name} (${event.actor.email})`
    : event.actor_label;
}

/** One row per event; the changes expand in a native `<details>` element. */
export function AuditTable({ events }: { events: readonly AuditEvent[] }) {
  if (events.length === 0) {
    return (
      <EmptyTable
        title="No audit events found"
        hint="Try different filters or a wider date range."
      />
    );
  }
  return (
    <div className="relative overflow-x-auto rounded-2xl border bg-card">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Audit events, newest first</caption>
        <thead className="border-b text-muted-foreground">
          <tr>
            {["Time", "Actor", "Action", "Target", "Details"].map((name) => (
              <th key={name} scope="col" className="px-4 py-3 font-medium">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y align-top">
          {events.map((event) => (
            <tr key={event.id}>
              <td className="px-4 py-3 whitespace-nowrap">
                <time dateTime={event.occurred_at}>
                  {formatDateTime(event.occurred_at)}
                </time>
              </td>
              <td className="px-4 py-3 break-words">{actorText(event)}</td>
              <td className="px-4 py-3 font-mono whitespace-nowrap">
                {event.action}
              </td>
              <td className="px-4 py-3 break-all">
                {event.target_type}{" "}
                <span className="font-mono">{event.target_id}</span>
              </td>
              <td className="px-4 py-3">
                <details className="group">
                  <summary className="cursor-pointer rounded-md font-medium text-primary outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
                    Changes
                    <span className="sr-only"> for event {event.id}</span>
                  </summary>
                  <div className="mt-2 min-w-64">
                    <AuditChanges changes={event.changes} />
                    {event.correlation_id ? (
                      <p className="mt-2 text-xs text-muted-foreground">
                        Correlation ID:{" "}
                        <span className="font-mono">
                          {event.correlation_id}
                        </span>
                      </p>
                    ) : null}
                  </div>
                </details>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
