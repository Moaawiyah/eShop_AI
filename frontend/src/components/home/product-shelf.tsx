"use client";

import { useId, useState, type ReactNode } from "react";

import { LiquidTabs } from "@/components/hairline/liquid-tabs";

export type ShelfView = { value: string; label: string; content: ReactNode };

/**
 * One shelf, several orders. Every view is rendered on the server and stays in the page, so
 * switching needs no request; images of a hidden view load when it is first shown.
 */
export function ProductShelf({
  title,
  views,
}: {
  title: ReactNode;
  views: readonly ShelfView[];
}) {
  const id = useId();
  const [current, setCurrent] = useState(views[0]?.value);
  return (
    <>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        {title}
        <LiquidTabs
          label="Sort products"
          size="lg"
          value={current}
          onValueChange={setCurrent}
          tabs={views.map(({ value, label }) => ({
            value,
            label,
            panelId: `${id}-${value}`,
          }))}
        />
      </div>
      {views.map(({ value, label, content }) => (
        <div
          key={value}
          id={`${id}-${value}`}
          role="tabpanel"
          aria-label={label}
          hidden={value !== current}
        >
          {content}
        </div>
      ))}
    </>
  );
}
