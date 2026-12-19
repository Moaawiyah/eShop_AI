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
    <>
      {/* Room below the footer, so the bar never covers the last links of a page. */}
      {items.length > 0 ? (
        <div aria-hidden="true" className="h-40 sm:h-32" />
      ) : null}
      <div className="pointer-events-none fixed inset-x-0 bottom-0 z-30 flex flex-col items-center gap-2 p-3">
        <div role="status" aria-live="polite" className="contents">
          {message ? (
            <p className="pointer-events-auto flex max-w-xl items-start gap-3 rounded-xl border bg-popover px-4 py-3 text-sm text-popover-foreground shadow-lg">
              <span>{message}</span>
              <button
                type="button"
                onClick={dismissMessage}
                aria-label="Dismiss message"
                className="inline-flex size-6 shrink-0 items-center justify-center rounded-sm hover:bg-muted pointer-coarse:-my-2.5 pointer-coarse:size-11"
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
            <p className="mr-auto text-sm font-medium sm:mr-0">
              Compare ({items.length} of {MAX_COMPARE})
            </p>
            {/* Phones: one scrolling row of its own, so products never run under the buttons. */}
            <ul className="order-last -m-1 flex min-w-0 basis-full gap-2 overflow-x-auto p-1 sm:order-none sm:m-0 sm:flex-1 sm:basis-0 sm:flex-wrap sm:overflow-visible sm:p-0">
              {items.map((item) => (
                <li
                  key={item.slug}
                  className="flex shrink-0 items-center gap-1 rounded-full border bg-secondary py-0.5 pr-0.5 pl-3 text-sm"
                >
                  <span className="max-w-40 truncate">{item.name}</span>
                  <button
                    type="button"
                    onClick={() => remove(item.slug)}
                    aria-label={`Remove ${item.name} from comparison`}
                    className="inline-flex size-7 shrink-0 items-center justify-center rounded-full hover:bg-muted pointer-coarse:size-11"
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
    </>
  );
}
