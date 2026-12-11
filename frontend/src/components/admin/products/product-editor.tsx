"use client";

import Link from "next/link";
import { useState } from "react";

import { StatusBadge } from "@/components/admin/products/status-badge";
import { catalogApi } from "@/lib/admin/api";
import { adminErrorMessage } from "@/lib/admin/messages";
import type { AdminBrand, AdminCategory, AdminProduct } from "@/lib/api/models";

import { ProductForm } from "./product-form";
import { ProductStatusActions } from "./product-status-actions";

type ProductEditorProps = {
  initial: AdminProduct;
  categories: readonly AdminCategory[];
  brands: readonly AdminBrand[];
  canWrite: boolean;
};

/**
 * Holds the product as last read so the form and the status actions always
 * send the current `updated_at`; reload fetches the latest version.
 */
export function ProductEditor({
  initial,
  categories,
  brands,
  canWrite,
}: ProductEditorProps) {
  const [product, setProduct] = useState(initial);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The change response may omit the exact stock; keep what was last read.
  const accept = (next: AdminProduct, message: string) => {
    setProduct((current) => ({
      ...next,
      on_hand: next.on_hand ?? current.on_hand,
    }));
    setNotice(message);
    setError(null);
  };

  async function reload(): Promise<void> {
    try {
      setProduct(await catalogApi.getProduct(product.id));
      setNotice("Loaded the latest version.");
      setError(null);
    } catch (failure) {
      setError(adminErrorMessage(failure));
    }
  }

  return (
    <div className="space-y-6">
      <section
        aria-label="Status and stock"
        className="flex flex-wrap items-center gap-x-8 gap-y-3 rounded-2xl border bg-card p-5"
      >
        <p className="flex items-center gap-2 text-sm">
          Status <StatusBadge status={product.status} />
        </p>
        <p className="text-sm">
          On hand:{" "}
          <strong className="tabular-nums">{product.on_hand ?? "n/a"}</strong>{" "}
          <span className="text-muted-foreground">(read-only) </span>
          <Link
            href="/admin/inventory"
            className="underline underline-offset-4 hover:text-primary"
          >
            Manage inventory
          </Link>
        </p>
        {canWrite ? (
          <ProductStatusActions
            product={product}
            onChanged={(next) => accept(next, "Status updated.")}
            onReload={() => void reload()}
          />
        ) : null}
      </section>
      <div role="status" className="text-sm font-medium text-success-text">
        {notice}
      </div>
      <div role="alert" className="text-sm font-medium text-destructive">
        {error}
      </div>
      <ProductForm
        key={product.updated_at}
        product={product}
        categories={categories}
        brands={brands}
        readOnly={!canWrite}
        onSaved={(next) => accept(next, "Changes saved.")}
        onReload={() => void reload()}
      />
    </div>
  );
}
