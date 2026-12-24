"use client";

import Link from "next/link";
import { useId, useState } from "react";

import { AvailabilityBadge } from "@/components/catalog/availability-badge";
import { Price } from "@/components/catalog/price";
import { ProductImage } from "@/components/catalog/product-image";
import { useIsRealworld } from "@/components/catalog/profile-context";
import { RatingSummary } from "@/components/catalog/rating-summary";
import { SimulatedNote } from "@/components/catalog/simulated-note";
import type { ProductDetail } from "@/lib/api/models";
import { compareHref } from "@/lib/compare/url";
import { buildCompareRows } from "@/lib/compare/rows";
import { cn } from "@/lib/utils";

const CELL = "min-w-44 border-b px-4 py-3 text-left align-top text-sm";
const ROW_HEAD =
  "sticky left-0 z-10 min-w-36 border-b bg-card px-4 py-3 text-left align-top text-sm font-medium";

/** Side-by-side comparison; specifications are aligned by attribute. */
export function CompareTable({
  products,
}: {
  products: readonly ProductDetail[];
}) {
  const id = useId();
  const [highlight, setHighlight] = useState(false);
  const realworld = useIsRealworld();
  const rows = buildCompareRows(products, { recordedOnly: realworld });
  const slugs = products.map((product) => product.slug);

  return (
    <div>
      <div className="mb-4 flex items-center gap-2">
        <input
          id={`${id}-highlight`}
          type="checkbox"
          checked={highlight}
          onChange={(event) => setHighlight(event.target.checked)}
          className="size-4 accent-primary"
        />
        <label htmlFor={`${id}-highlight`} className="text-sm font-medium">
          Highlight differences
        </label>
      </div>
      {/* Focusable so keyboard users can scroll the table horizontally. `relative`
          contains the absolutely positioned sr-only text: without it that text is
          positioned against the viewport and widens the page (360 px overflow). */}
      <div
        tabIndex={0}
        role="region"
        aria-label="Comparison table"
        className="relative overflow-x-auto rounded-2xl border bg-card"
      >
        <table className="w-full border-collapse">
          <caption className="sr-only">
            Specifications of {products.map((p) => p.name).join(", ")}
          </caption>
          <thead>
            <tr>
              <th scope="col" className={cn(ROW_HEAD, "font-semibold")}>
                Product
              </th>
              {products.map((product) => (
                <th key={product.slug} scope="col" className={CELL}>
                  <div className="relative mb-3 aspect-square w-28 overflow-hidden rounded-xl bg-muted">
                    <ProductImage image={product.image} sizes="112px" />
                  </div>
                  <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                    {product.brand.name}
                  </p>
                  <Link
                    href={`/p/${encodeURIComponent(product.slug)}`}
                    className="font-medium hover:underline"
                  >
                    {product.name}
                  </Link>
                  <Price
                    priceCents={product.price_cents}
                    listPriceCents={product.list_price_cents}
                    className="mt-2 font-normal"
                  />
                  <SimulatedNote className="mt-1" />
                  <div className="mt-1">
                    <AvailabilityBadge availability={product.availability} />
                  </div>
                  <RatingSummary rating={product.rating} className="mt-2" />
                  <Link
                    href={compareHref(slugs.filter((s) => s !== product.slug))}
                    className="mt-2 inline-block text-xs font-normal text-primary underline-offset-4 hover:underline"
                    aria-label={`Remove ${product.name} from comparison`}
                  >
                    Remove
                  </Link>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const marked = highlight && row.differs;
              return (
                <tr key={row.key} className={cn(marked && "bg-accent/50")}>
                  <th
                    scope="row"
                    className={cn(ROW_HEAD, marked && "bg-accent")}
                  >
                    {row.name}
                    {marked ? (
                      <span className="mt-1 block text-xs font-normal text-primary">
                        Differs
                      </span>
                    ) : null}
                  </th>
                  {row.cells.map((cell, index) => (
                    <td key={products[index]?.slug} className={CELL}>
                      {cell ? (
                        cell.display
                      ) : realworld ? (
                        "Not stated"
                      ) : (
                        <>
                          <span aria-hidden="true">—</span>
                          <span className="sr-only">Not specified</span>
                        </>
                      )}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
