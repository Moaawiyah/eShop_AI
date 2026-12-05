"use client";

import { XIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { MAX_COMPARE } from "@/lib/compare/rules";
import { compareHref } from "@/lib/compare/url";

import { useCompare } from "./compare-provider";

/**
 * Selected products plus the live region for add/remove outcomes. The region
 * is always mounted so screen readers announce later changes (aria-live).
 */
export function CompareTray() {
  const { items, message, remove, clear, dismissMessage } = useCompare();
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-30 flex flex-col items-center gap-2 p-3">
      <div role="status" aria-live="polite" className="contents">
        {message ? (
          <p className="pointer-events-auto flex max-w-xl items-start gap-3 rounded-xl border bg-popover px-4 py-3 text-sm text-popover-foreground shadow-lg">
            <span>{message}</span>
            <button
              type="button"
              onClick={dismissMessage}
              aria-label="Dismiss message"
              className="rounded-sm p-0.5 hover:bg-muted"
            >
              <XIcon className="size-4" aria-hidden="true" />
            </button>
          </p>
        ) : null}
      </div>
      {items.length > 0 ? (
        <section
          aria-label="Product comparison"
          className="pointer-events-auto flex w-full max-w-4xl flex-wrap items-center gap-3 rounded-2xl border bg-popover p-3 text-popover-foreground shadow-lg"
        >
          <p className="text-sm font-medium">
            Compare ({items.length} of {MAX_COMPARE})
          </p>
          <ul className="flex min-w-0 flex-1 flex-wrap gap-2">
            {items.map((item) => (
              <li
                key={item.slug}
                className="flex items-center gap-1 rounded-full border bg-secondary py-0.5 pr-0.5 pl-3 text-sm"
              >
                <span className="max-w-40 truncate">{item.name}</span>
                <button
                  type="button"
                  onClick={() => remove(item.slug)}
                  aria-label={`Remove ${item.name} from comparison`}
                  className="rounded-full p-1.5 hover:bg-muted"
                >
                  <XIcon className="size-3.5" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
          <Button variant="ghost" size="sm" onClick={clear}>
            Clear
          </Button>
          <Button asChild size="sm">
            <Link href={compareHref(items.map((item) => item.slug))}>
              Compare now
            </Link>
          </Button>
        </section>
      ) : null}
    </div>
  );
}
