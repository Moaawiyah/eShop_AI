import { AlertTriangleIcon } from "lucide-react";

import type { CartNotice } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

/** Plain text per notice code; the server's message is not rendered. */
export function noticeText(notice: CartNotice): string {
  switch (notice.code) {
    case "price_changed":
      return notice.previous_price_cents != null &&
        notice.current_price_cents != null
        ? `Price changed from ${formatUsd(notice.previous_price_cents)} to ${formatUsd(notice.current_price_cents)}.`
        : "The price of this item changed.";
    case "availability_changed":
      return "The availability of this item changed.";
    case "unavailable":
      return "This item is no longer available. Remove it to continue.";
  }
}

/** Per-line notices; text and icon, never colour alone. */
export function CartNotices({ notices }: { notices: readonly CartNotice[] }) {
  if (notices.length === 0) return null;
  return (
    <ul className="mt-2 space-y-1">
      {notices.map((notice) => (
        <li
          key={notice.code}
          className="flex items-start gap-1.5 text-sm font-medium text-[oklch(0.4_0.1_70)] dark:text-[oklch(0.88_0.1_85)]"
        >
          <AlertTriangleIcon
            className="mt-0.5 size-4 shrink-0"
            aria-hidden="true"
          />
          <span>{noticeText(notice)}</span>
        </li>
      ))}
    </ul>
  );
}
