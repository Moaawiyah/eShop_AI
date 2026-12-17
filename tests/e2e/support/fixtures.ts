import { test as base, expect, type Page } from "@playwright/test";

import { ANONYMOUS, registerViaApi, signInViaApi } from "./api";
import { discoverCatalog, type CatalogFacts } from "./catalog";
import { newCustomer, type Customer } from "./env";
import { hydrateOnNavigation } from "./hydration";
import { recordCookies } from "./leak-capture";

type Fixtures = {
  /** A freshly registered synthetic customer (not signed in). */
  customer: Customer;
  /** A page whose context is signed in as `customer`. */
  signedInPage: Page;
};
type WorkerFixtures = { catalog: CatalogFacts };

export const test = base.extend<Fixtures, WorkerFixtures>({
  // Auto fixture (SHOP-082): the session cookies of every browser context are scanned for in the logs.
  context: async ({ context }, use) => {
    await use(context);
    recordCookies(await context.cookies());
  },
  page: async ({ page }, use) => {
    await use(hydrateOnNavigation(page));
  },
  catalog: [
    async ({ playwright }, use, workerInfo) => {
      const baseURL = workerInfo.project.use.baseURL;
      const api = await playwright.request.newContext({ baseURL, storageState: ANONYMOUS });
      await use(await discoverCatalog(api));
      await api.dispose();
    },
    { scope: "worker" },
  ],
  customer: async ({ playwright, baseURL }, use) => {
    const api = await playwright.request.newContext({ baseURL, storageState: ANONYMOUS });
    const customer = newCustomer();
    await registerViaApi(api, baseURL ?? "", customer);
    await api.dispose();
    await use(customer);
  },
  signedInPage: async ({ page, context, customer, baseURL }, use) => {
    await signInViaApi(context.request, baseURL ?? "", customer);
    await use(page);
  },
});

export { expect };
