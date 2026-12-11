import Link from "next/link";

import type { Dashboard } from "@/lib/api/models";

/** The most urgent low-stock and out-of-stock products, linking to the inventory page. */
export function LowStockList({
  inventory,
}: {
  inventory: Dashboard["inventory"];
}) {
  return (
    <section
      aria-labelledby="low-stock-heading"
      className="rounded-2xl border bg-card p-5"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="low-stock-heading" className="text-lg font-semibold">
          Needs restocking
        </h2>
        <Link
          href="/admin/inventory"
          className="text-sm font-medium text-primary underline-offset-4 hover:underline"
        >
          Open inventory
        </Link>
      </div>
      {inventory.urgent.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">
          No active products are low or out of stock.
        </p>
      ) : (
        <ul className="mt-4 divide-y">
          {inventory.urgent.map((product) => (
            <li
              key={product.product_id}
              className="flex flex-col gap-1 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-3"
            >
              <div className="min-w-0">
                <p className="truncate font-medium">{product.name}</p>
                <p className="font-mono text-xs text-muted-foreground">
                  {product.sku}
                </p>
              </div>
              <p className="text-sm sm:shrink-0 sm:text-right">
                <span
                  className={
                    product.availability === "out_of_stock"
                      ? "rounded-full bg-warning-surface px-2 py-0.5 font-medium text-warning-text"
                      : "rounded-full bg-secondary px-2 py-0.5 font-medium text-secondary-foreground"
                  }
                >
                  {product.availability === "out_of_stock"
                    ? "Out of stock"
                    : "Low stock"}
                </span>
                <span className="ml-2 text-muted-foreground tabular-nums">
                  {product.on_hand} left (alert at {product.low_stock_threshold}
                  )
                </span>
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Import jobs arrive in M5; this card says so instead of showing invented jobs. */
export function ImportsCard({ imports }: { imports: Dashboard["imports"] }) {
  return (
    <section
      aria-labelledby="imports-heading"
      className="rounded-2xl border border-dashed bg-card p-5"
    >
      <h2 id="imports-heading" className="text-lg font-semibold">
        Imports
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">
        Available in {imports.available_from}. Product import jobs and their
        status will appear here once the import pipeline exists.
      </p>
    </section>
  );
}
