// AC-019: the back office refuses customers and anonymous visitors, on the server and in the UI.
import { send } from "../support/commerce";
import { expect, test } from "../support/fixtures";

const READS = [
  "/api/v1/admin/dashboard",
  "/api/v1/admin/products",
  "/api/v1/admin/categories",
  "/api/v1/admin/inventory",
  "/api/v1/admin/orders",
  "/api/v1/admin/customers",
  "/api/v1/admin/users",
  "/api/v1/admin/audit",
];

const WRITES: { method: "POST" | "PUT" | "PATCH" | "DELETE"; path: string; data?: unknown }[] = [
  { method: "POST", path: "/api/v1/admin/products", data: { sku: "X-1", slug: "x-1", name: "X", brand: "B", category_id: 1, price_cents: 100 } },
  { method: "POST", path: "/api/v1/admin/products/1/status", data: { status: "active", updated_at: "2026-01-01T00:00:00Z" } },
  { method: "POST", path: "/api/v1/admin/categories", data: { slug: "x", name: "X" } },
  { method: "POST", path: "/api/v1/admin/inventory/1/adjustments", data: { delta: 1, reason: "received" } },
  { method: "POST", path: "/api/v1/admin/orders/ES-NOPE/transitions", data: { status: "processing" } },
  { method: "POST", path: "/api/v1/admin/customers/1/disable" },
  { method: "PUT", path: "/api/v1/admin/users/1/roles/administrator" },
  { method: "DELETE", path: "/api/v1/admin/users/1/roles/administrator" },
];

test("a signed-in customer gets 403 on admin reads and on writes with a valid CSRF token", async ({
  signedInPage: page,
  baseURL,
}) => {
  const who = { request: page.context().request, baseURL: baseURL ?? "" };
  for (const path of READS) {
    expect((await who.request.get(path)).status(), `GET ${path}`).toBe(403);
  }
  for (const { method, path, data } of WRITES) {
    const response = await send(who, method, path, data);
    expect(response.status(), `${method} ${path}`).toBe(403);
    const body = (await response.json()) as { code: string; detail?: string };
    expect(body.code).toBe("permission_denied");
    expect(JSON.stringify(body)).not.toMatch(/Traceback|File "|sqlalchemy/i);
  }
});

test("anonymous visitors get 401 from the admin API", async ({ request }) => {
  for (const path of READS) {
    expect((await request.get(path)).status(), `GET ${path}`).toBe(401);
  }
});

test("a customer visiting /admin sees the not-authorized view, never the back office", async ({
  signedInPage: page,
}) => {
  for (const path of ["/admin", "/admin/products", "/admin/audit", "/admin/roles"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: "Not authorized", level: 1 })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Admin" })).toHaveCount(0);
  }
});

test("an anonymous visitor is redirected to sign-in with the back office as the next page", async ({
  page,
}) => {
  await page.goto("/admin/audit");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fadmin$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});
