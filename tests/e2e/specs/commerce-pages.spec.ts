// AC-032, AC-029, NFR-USE-001: the cart, checkout and account pages are accessible in both
// themes, never show exact stock, and do not scroll sideways (this file also runs at 360 px).
import { expectNoSeriousViolations, useTheme, type Theme } from "../support/a11y";
import type { CatalogFacts } from "../support/catalog";
import { ADDRESS, addToCart, orderViaApi, send } from "../support/commerce";
import { expectNoCardFields, expectNoExactStock, expectNoHorizontalOverflow } from "../support/checks";
import { expect, test } from "../support/fixtures";

type Seed = { order: string };
type PageDef = {
  name: string;
  path: (seed: Seed) => string;
  ready: string;
  seeded: boolean;
  card?: boolean;
};

const PAGES: PageDef[] = [
  { name: "cart with items", path: () => "/cart", ready: "Order summary", seeded: true },
  { name: "empty cart", path: () => "/cart", ready: "Your cart is empty", seeded: false },
  { name: "checkout", path: () => "/checkout", ready: "Shipping method", seeded: true, card: true },
  {
    name: "confirmation",
    path: (s) => `/checkout/confirmation/${s.order}`,
    ready: "Thank you for your order",
    seeded: true,
    card: true,
  },
  { name: "orders", path: () => "/account/orders", ready: "Your orders", seeded: true },
  { name: "order detail", path: (s) => `/account/orders/${s.order}`, ready: "Tracking", seeded: true },
  { name: "addresses", path: () => "/account/addresses", ready: "Saved addresses (1 of 10)", seeded: true },
  { name: "wishlist", path: () => "/account/wishlist", ready: "Your wishlist", seeded: true },
];

/** One paid order, a saved address, a wishlist entry and an item left in the cart. */
async function seedShopper(
  page: import("@playwright/test").Page,
  baseURL: string,
  catalog: CatalogFacts,
): Promise<Seed> {
  const [a, b, c] = catalog.buyable;
  if (!a || !b || !c) throw new Error("need three buyable products");
  const who = { request: page.context().request, baseURL };
  const order = await orderViaApi(who, a.product_id);
  expect((await send(who, "POST", "/api/v1/me/addresses", { ...ADDRESS, is_default: true })).status()).toBe(201);
  expect((await send(who, "PUT", `/api/v1/me/wishlist/${b.product_id}`)).status()).toBe(200);
  await addToCart(who, c.product_id, 1);
  return { order };
}

async function open(page: import("@playwright/test").Page, def: PageDef, seed: Seed) {
  await page.goto(def.path(seed));
  await expect(page.getByText(def.ready).first()).toBeVisible();
}

for (const def of PAGES) {
  test.describe(def.name, () => {
    for (const theme of ["light", "dark"] as Theme[]) {
      test(`${theme} theme has no serious or critical accessibility violations`, async ({
        signedInPage: page,
        baseURL,
        catalog,
      }) => {
        const seed = def.seeded ? await seedShopper(page, baseURL ?? "", catalog) : { order: "" };
        await useTheme(page, theme);
        await open(page, def, seed);
        await expect(page.locator("html")).toHaveClass(theme === "dark" ? /dark/ : /^(?!.*dark)/);
        await expectNoSeriousViolations(page);
      });
    }

    test("has no horizontal overflow, exact stock or card fields", async ({
      signedInPage: page,
      baseURL,
      catalog,
    }) => {
      const seed = def.seeded ? await seedShopper(page, baseURL ?? "", catalog) : { order: "" };
      await open(page, def, seed);
      await expectNoHorizontalOverflow(page);
      await expectNoExactStock(page);
      await expectNoCardFields(page);
    });
  });
}
