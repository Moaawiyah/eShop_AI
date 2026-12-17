// SHOP-078, NFR-REL: real dependency outages on the production container stack. The `resilience`
// Playwright project runs this file last and alone (it stops Redis and pauses PostgreSQL), so no other
// spec ever sees the stack down. Every wait polls an observable condition; there are no fixed sleeps.
//
// Documented behaviour under test (ARCHITECTURE 12.5):
//   Redis down:    readiness stays up (non-critical), catalog reads and search continue, sessions, sign-in,
//                  checkout and assistant turns answer a safe 503 (they need the session in Redis).
//   PostgreSQL:    readiness fails, the API answers a safe 503, liveness stays up, recovery needs no restart.
import { expect as baseExpect, type APIRequestContext, type APIResponse } from "@playwright/test";

import { ANONYMOUS, csrfToken, originOf, signInViaApi } from "../support/api";
import { createCategory, tag } from "../support/admin-data";
import { csvOf, importCsv, waitForJob } from "../support/admin-jobs";
import { test, expect, send } from "../support/admin-fixtures";
import {
  addToCart,
  apiShopper,
  getCart,
  idempotencyKey,
  orderBody,
  type ApiShopper,
} from "../support/commerce";
import {
  BACKEND_URL,
  inspectService,
  pause,
  psql,
  restoreStack,
  start,
  stop,
  unpause,
} from "../support/compose";

test.describe.configure({ mode: "serial" });

type Problem = { status: number; code: string; correlation_id: string; detail: string };

/** A problem response is safe: stable code, a correlation ID, and nothing from the internals. */
async function expectSafeProblem(response: APIResponse, status: number): Promise<Problem> {
  expect(response.status()).toBe(status);
  const text = await response.text();
  const body = JSON.parse(text) as Problem;
  expect(body.status).toBe(status);
  expect(body.correlation_id, "correlation ID").toMatch(/^[0-9a-f]{16,}$/);
  expect(text).not.toMatch(
    /Traceback|File "|postgres(ql)?:\/\/|redis:\/\/|asyncpg|psycopg|sqlalchemy|ConnectionError|errno|password/i,
  );
  return body;
}

const ready = (request: APIRequestContext) =>
  request.get(`${BACKEND_URL}/health/ready`, { timeout: 20_000 });
const live = (request: APIRequestContext) =>
  request.get(`${BACKEND_URL}/health/live`, { timeout: 20_000 });

/** A signed-in shopper; the sign-in may still be throttled by the preceding rate-limit spec (<= 60 s). */
async function signedInShopper(
  playwright: Parameters<typeof apiShopper>[0],
  baseURL: string,
): Promise<ApiShopper> {
  let shopper: ApiShopper | undefined;
  await baseExpect(async () => {
    shopper = await apiShopper(playwright, baseURL);
  }).toPass({ timeout: 90_000, intervals: [2_000, 5_000] });
  if (!shopper) throw new Error("no shopper");
  return shopper;
}

async function backendRestarts(): Promise<number> {
  return (await inspectService("backend")).restartCount;
}

test.afterEach(async () => {
  await restoreStack(); // never leave the stack down, whatever failed
});

test("O1 Redis outage: reads continue, session routes answer a safe 503, recovery needs no restart", async ({
  playwright,
  baseURL,
  catalog,
}) => {
  const origin = baseURL ?? "";
  const shopper = await signedInShopper(playwright, origin);
  const item = catalog.buyable[0];
  if (!item) throw new Error("no buyable product");
  await addToCart(shopper, item.product_id, 1);
  const token = await csrfToken(shopper.request); // fetched while Redis is up: the cookie and token pair
  const headers = { "x-csrf-token": token, origin: originOf(origin) };
  const onHand = () =>
    psql(`SELECT on_hand FROM inventory_items WHERE product_id = ${Number(item.product_id)}`);
  const stockBefore = await onHand();
  const restartsBefore = await backendRestarts();
  const anonymous = await playwright.request.newContext({
    baseURL: origin,
    storageState: ANONYMOUS,
  });

  await stop("redis");
  try {
    // Catalog reads and keyword search keep working without Redis (the assistant fallback uses them).
    const products = await anonymous.get(`/api/v1/products?q=${encodeURIComponent("laptop")}`);
    expect(products.status()).toBe(200);
    expect(((await products.json()) as { items: unknown[] }).items.length).toBeGreaterThan(0);
    expect((await live(anonymous)).status()).toBe(200);
    // Redis is a non-critical readiness check: the instance stays in rotation, degraded.
    expect((await ready(anonymous)).status()).toBe(200);

    // Sign-in fails closed with a safe 503.
    const signIn = await shopper.request.post("/api/v1/auth/sign-in", {
      headers,
      data: { email: shopper.customer.email, password: shopper.customer.password },
    });
    const problem = await expectSafeProblem(signIn, 503);
    expect(problem.code).toBe("service_unavailable");
    expect(signIn.headers()["retry-after"]).toBeDefined();

    // Checkout is refused; nothing is sold: no order, stock unchanged.
    const body = orderBody(0);
    const checkout = await shopper.request.post("/api/v1/orders", {
      headers: { ...headers, "idempotency-key": idempotencyKey() },
      data: body,
    });
    await expectSafeProblem(checkout, 503);
    expect(await onHand()).toBe(stockBefore);

    // An assistant turn cannot pass the session-bound CSRF check: a safe 503, never a 500 or a hang.
    const turn = await shopper.request.post("/api/v1/assistant/messages", {
      headers,
      data: { message: "laptop" },
    });
    await expectSafeProblem(turn, 503);
  } finally {
    await start("redis");
  }

  // Recovery without a backend restart: wait for the session store, then everything works again.
  await expect
    .poll(async () => (await anonymous.get("/api/v1/auth/csrf")).status(), {
      timeout: 60_000,
      intervals: [1_000],
    })
    .toBe(200);
  const again = await playwright.request.newContext({ baseURL: origin, storageState: ANONYMOUS });
  await signInViaApi(again, origin, shopper.customer); // sessions did not survive: a new sign-in works
  const cart = await getCart(again);
  expect(cart.lines.map((l) => l.product.product_id)).toContain(item.product_id);
  const orders = await again.get("/api/v1/orders");
  expect(orders.status()).toBe(200);
  expect(((await orders.json()) as { items: unknown[] }).items).toHaveLength(0);
  expect(await onHand()).toBe(stockBefore);
  expect(await backendRestarts(), "no backend restart").toBe(restartsBefore);
  await anonymous.dispose();
  await again.dispose();
  await shopper.request.dispose();
});

test("O2 PostgreSQL outage: not ready, safe 503, still alive, recovers without a restart", async ({
  playwright,
  baseURL,
}) => {
  const anonymous = await playwright.request.newContext({
    baseURL: baseURL ?? "",
    storageState: ANONYMOUS,
  });
  const restartsBefore = await backendRestarts();
  await pause("postgres");
  try {
    await expect
      .poll(async () => (await ready(anonymous)).status(), { timeout: 60_000, intervals: [1_000] })
      .toBe(503);
    expect(await (await ready(anonymous)).json()).toEqual({ status: "not_ready" });
    expect((await live(anonymous)).status(), "liveness is independent of dependencies").toBe(200);
    const response = await anonymous.get("/api/v1/products?q=laptop", { timeout: 60_000 });
    const problem = await expectSafeProblem(response, 503);
    expect(problem.code).toBe("service_unavailable");
  } finally {
    await unpause("postgres");
  }
  await expect
    .poll(async () => (await ready(anonymous)).status(), { timeout: 60_000, intervals: [1_000] })
    .toBe(200);
  await expect
    .poll(async () => (await anonymous.get("/api/v1/products?q=laptop")).status(), {
      timeout: 60_000,
      intervals: [1_000],
    })
    .toBe(200);
  expect(await backendRestarts(), "no backend restart").toBe(restartsBefore);
  await anonymous.dispose();
});

test("O3 the worker survives a database outage and still runs jobs", async ({
  admin,
  playwright,
  baseURL,
}) => {
  // The fixture's session was created before O1 stopped Redis (sessions did not survive): sign in anew.
  const request = await playwright.request.newContext({
    baseURL: baseURL ?? "",
    storageState: ANONYMOUS,
  });
  await signInViaApi(request, baseURL ?? "", admin.account);
  const api = { request, baseURL: baseURL ?? "" };
  const category = await createCategory(api);
  const before = await inspectService("worker");
  expect(before.status).toBe("running");

  await pause("postgres");
  try {
    await expect
      .poll(async () => (await ready(api.request)).status(), {
        timeout: 60_000,
        intervals: [1_000],
      })
      .toBe(503);
  } finally {
    await unpause("postgres");
  }
  await expect
    .poll(async () => (await ready(api.request)).status(), { timeout: 60_000, intervals: [1_000] })
    .toBe(200);

  const t = tag();
  const csv = csvOf([
    {
      externalId: `res-${t}`,
      name: `Resilience ${t}`,
      category: category.slug,
      priceCents: 12_300,
    },
  ]);
  const staged = await importCsv(api, csv, `e2e-resilience-${t}`, `res-${t}.csv`);
  await waitForJob(api, staged.jobId, "succeeded");

  await expect
    .poll(async () => (await inspectService("worker")).health, {
      timeout: 120_000,
      intervals: [2_000],
    })
    .toBe("healthy");
  const after = await inspectService("worker");
  expect(after.status).toBe("running");
  expect(after.restartCount, "worker was not restarted").toBe(before.restartCount);
  await request.dispose();
});
