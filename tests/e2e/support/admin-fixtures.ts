import type { APIRequestContext, Browser, Page } from "@playwright/test";

import { ANONYMOUS, signInViaApi } from "./api";
import { createAdminAccount } from "./admin-account";
import type { Customer } from "./env";
import { expect, test as base } from "./fixtures";
import { hydrateOnNavigation } from "./hydration";
import { apiShopper, orderViaApi, send } from "./commerce";

type StorageState = Awaited<ReturnType<APIRequestContext["storageState"]>>;

/** One synthetic administrator per worker, signed in once. */
export type AdminSession = { account: Customer; id: number; state: StorageState };
export type AdminWho = { request: APIRequestContext; baseURL: string };

/** One product, one paid order and one customer to open in the detail pages. */
export type Sample = { productId: number; orderNumber: string; customerId: number };

type WorkerFixtures = { admin: AdminSession; sample: Sample };
type TestFixtures = { api: AdminWho };

/**
 * The `page` and `context` of these tests are signed in as the worker's administrator (through the
 * normal sign-in, so the session has the stricter staff timeouts). Customers get their own contexts
 * (`customerPage`). Every worker owns its administrator, so audit entries are attributable per worker.
 */
export const test = base.extend<TestFixtures, WorkerFixtures>({
  admin: [
    async ({ playwright }, use, workerInfo) => {
      const baseURL = workerInfo.project.use.baseURL ?? "";
      const account = await createAdminAccount();
      const request = await playwright.request.newContext({ baseURL, storageState: ANONYMOUS });
      await signInViaApi(request, baseURL, account);
      const state = await request.storageState();
      const found = await request.get(
        `/api/v1/admin/users/by-email?email=${encodeURIComponent(account.email)}`,
      );
      expect(found.status(), "look the administrator up").toBe(200);
      const { id } = (await found.json()) as { id: number };
      await request.dispose();
      await use({ account, id, state });
    },
    { scope: "worker" },
  ],
  sample: [
    async ({ admin, playwright, catalog }, use, workerInfo) => {
      const baseURL = workerInfo.project.use.baseURL ?? "";
      const shopper = await apiShopper(playwright, baseURL);
      const [item] = catalog.buyable;
      if (!item) throw new Error("no buyable product");
      const orderNumber = await orderViaApi(shopper, item.product_id, 1);
      const request = await playwright.request.newContext({ baseURL, storageState: admin.state });
      const find = async (path: string) => (await (await request.get(path)).json()) as { items: { id: number }[] };
      const customers = await find(`/api/v1/admin/customers?email=${encodeURIComponent(shopper.customer.email)}`);
      const products = await find("/api/v1/admin/products?page_size=1");
      await request.dispose();
      const customerId = customers.items[0]?.id;
      const productId = products.items[0]?.id;
      if (customerId === undefined || productId === undefined) throw new Error("sample data missing");
      await use({ productId, orderNumber, customerId });
    },
    { scope: "worker" },
  ],
  storageState: async ({ admin }, use) => {
    await use(admin.state);
  },
  api: async ({ context, baseURL }, use) => {
    await use({ request: context.request, baseURL: baseURL ?? "" });
  },
});

/** A second browser context signed in as the given customer (own cookie jar). */
export async function customerPage(
  browser: Browser,
  baseURL: string,
  customer: Customer,
): Promise<Page> {
  const context = await browser.newContext({ baseURL, storageState: ANONYMOUS });
  await signInViaApi(context.request, baseURL, customer);
  return hydrateOnNavigation(await context.newPage());
}

export { expect, send };
