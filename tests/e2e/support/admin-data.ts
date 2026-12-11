import { randomBytes } from "node:crypto";

import { expect } from "@playwright/test";

import type { AdminWho } from "./admin-fixtures";
import { send } from "./commerce";

export const DEMO_IMAGE = {
  url: "/demo/placeholders/audio.svg",
  alt_text: "Synthetic placeholder",
  attribution: "eShop_AI demo",
  license: "Unspecified",
};

export type OwnCategory = { id: number; slug: string; name: string };
export type OwnProduct = {
  id: number;
  sku: string;
  slug: string;
  name: string;
  tag: string;
  updated_at: string;
};

type Json = Record<string, unknown>;

export const tag = (): string => randomBytes(4).toString("hex");

async function ok<T>(response: Awaited<ReturnType<typeof send>>, what: string): Promise<T> {
  expect(response.status(), `${what}: ${await response.text()}`).toBeLessThan(300);
  return (await response.json()) as T;
}

/**
 * A top-level category of its own with two required specifications (numeric and text), so the specs
 * never touch the demo categories the storefront specs count.
 */
export async function createCategory(who: AdminWho): Promise<OwnCategory> {
  const t = tag();
  const created = await ok<{ id: number; slug: string; name: string; updated_at: string }>(
    await send(who, "POST", "/api/v1/admin/categories", { slug: `e2e-cat-${t}`, name: `E2E Cat ${t}` }),
    "create category",
  );
  await ok(
    await send(who, "PUT", `/api/v1/admin/categories/${created.id}/attributes`, {
      updated_at: created.updated_at,
      attributes: [
        { key: "screen_size_in", name: "Screen size", data_type: "numeric", unit: "in", required: true },
        { key: "panel_type", name: "Panel type", data_type: "text", required: true },
      ],
    }),
    "set attributes",
  );
  return { id: created.id, slug: created.slug, name: created.name };
}

export const SPECS = { screen_size_in: 27.5, panel_type: "IPS" };

/** A draft product with required specs and one image; `activate` makes it visible. */
export async function createProduct(
  who: AdminWho,
  categoryId: number,
  options: { activate?: boolean } = {},
): Promise<OwnProduct> {
  const t = tag();
  const body: Json = {
    sku: `E2E-${t.toUpperCase()}`,
    slug: `e2e-item-${t}`,
    name: `E2E Item ${t}`,
    description: "Synthetic product for end-to-end tests.",
    brand: `E2E Brand ${t}`,
    category_id: categoryId,
    price_cents: 4999,
    specifications: SPECS,
    images: [DEMO_IMAGE],
  };
  let product = await ok<{ id: number; updated_at: string }>(
    await send(who, "POST", "/api/v1/admin/products", body),
    "create product",
  );
  if (options.activate) {
    product = await ok(
      await send(who, "POST", `/api/v1/admin/products/${product.id}/status`, {
        status: "active",
        updated_at: product.updated_at,
      }),
      "activate product",
    );
  }
  return {
    id: product.id,
    sku: body.sku as string,
    slug: body.slug as string,
    name: body.name as string,
    tag: t,
    updated_at: product.updated_at,
  };
}

export async function adjustStock(
  who: AdminWho,
  productId: number,
  delta: number,
  reason = "received",
): Promise<void> {
  await ok(
    await send(who, "POST", `/api/v1/admin/inventory/${productId}/adjustments`, { delta, reason }),
    "adjust stock",
  );
}

/** Best-effort cleanup: archives the product and the category so the storefront stays unchanged. */
export async function retire(who: AdminWho, product: OwnProduct | null, category: OwnCategory) {
  try {
    if (product) {
      const current = await (
        await who.request.get(`/api/v1/admin/products/${product.id}`)
      ).json();
      await send(who, "POST", `/api/v1/admin/products/${product.id}/status`, {
        status: "archived",
        updated_at: (current as { updated_at: string }).updated_at,
      });
    }
    const tree = (await (await who.request.get("/api/v1/admin/categories")).json()) as {
      items: { id: number; updated_at: string }[];
    };
    const own = tree.items.find((c) => c.id === category.id);
    if (own) {
      await send(who, "POST", `/api/v1/admin/categories/${category.id}/archive`, {
        updated_at: own.updated_at,
      });
    }
  } catch {
    /* cleanup must never fail a test */
  }
}

export type AuditEvent = {
  id: number;
  action: string;
  target_type: string;
  target_id: string;
  actor: { id: number; email: string } | null;
  occurred_at: string;
  changes: Record<string, unknown>;
};

/** The audit log through the API (newest first). */
export async function auditEvents(
  who: AdminWho,
  params: Record<string, string | number>,
): Promise<{ items: AuditEvent[]; total: number; raw: string }> {
  const query = new URLSearchParams(
    Object.entries({ page_size: 100, ...params }).map(([k, v]) => [k, String(v)]),
  );
  const response = await who.request.get(`/api/v1/admin/audit?${query}`);
  expect(response.status(), "audit list").toBe(200);
  const raw = await response.text();
  const body = JSON.parse(raw) as { items: AuditEvent[]; pagination: { total_items: number } };
  return { items: body.items, total: body.pagination.total_items, raw };
}
