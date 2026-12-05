import { CircleCheckIcon, CircleDashedIcon } from "lucide-react";

import type { TimelineEntry } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";

export const SIMULATED_TRACKING = "Estimated — simulated tracking";

/** Occurred events and clearly labelled projected (simulated) steps. */
export function TrackingTimeline({
  timeline,
  trackingNumber,
}: {
  timeline: readonly TimelineEntry[];
  trackingNumber: string | null;
}) {
  return (
    <section aria-labelledby="timeline-heading">
      <h2 id="timeline-heading" className="text-lg font-semibold">
        Tracking
      </h2>
      <p className="mt-1 text-sm text-muted-foreground">
        Tracking is simulated; no real carrier is involved.
        {trackingNumber ? (
          <>
            {" "}
            Tracking number:{" "}
            <span className="font-mono font-medium text-foreground">
              {trackingNumber}
            </span>
          </>
        ) : null}
      </p>
      <ol className="mt-4 space-y-4">
        {timeline.map((entry) => {
          const projected = entry.simulated || !entry.occurred;
          const Icon = entry.occurred ? CircleCheckIcon : CircleDashedIcon;
          return (
            <li key={`${entry.code}-${entry.at}`} className="flex gap-3">
              <Icon
                aria-hidden="true"
                className={
                  entry.occurred
                    ? "mt-0.5 size-5 shrink-0 text-primary"
                    : "mt-0.5 size-5 shrink-0 text-muted-foreground"
                }
              />
              <div className="min-w-0 text-sm">
                <p className="font-medium">
                  {entry.label}{" "}
                  <span className="sr-only">
                    {entry.occurred ? "(completed)" : "(upcoming)"}
                  </span>
                </p>
                <p className="text-muted-foreground">
                  {projected ? "Estimated " : ""}
                  <time dateTime={entry.at}>{formatDateTime(entry.at)}</time>
                </p>
                {projected ? (
                  <p className="text-xs font-medium text-muted-foreground">
                    {SIMULATED_TRACKING}
                  </p>
                ) : null}
                {entry.note ? (
                  <p className="text-muted-foreground">{entry.note}</p>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
