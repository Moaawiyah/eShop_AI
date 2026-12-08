// AC-016: an order is placed once per Idempotency-Key, however often it is submitted.
import {
  addToCart,
  apiShopper,
  getCart,
  idempotencyKey,
  orderBody,
  send,
  type ApiShopper,
} from "../support/commerce";
import { confirmedOrderNumber, placeOrderButton, prepareCheckout } from "../support/checkout-ui";
import { expect, test } from "../support/fixtures";

type Order = { order_number: string; status: string; total_cents: number };
type Problem = { code: string };

async function shopperWithCart(
  playwright: Parameters<typeof apiShopper>[0],
  baseURL: string,
  productId: number,
): Promise<{ shopper: ApiShopper; total: number }> {
  const shopper = await apiShopper(playwright, baseURL);
  const cart = await addToCart(shopper, productId, 1);
  const total = cart.shipping_options.find((o) => o.method === "standard")?.total_cents ?? 0;
  return { shopper, total };
}

test("the same key and body return the original order (201, then 200)", async ({
  playwright,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const { shopper, total } = await shopperWithCart(playwright, baseURL ?? "", item.product_id);
  const key = idempotencyKey();
  const place = () =>
    send(shopper, "POST", "/api/v1/orders", orderBody(total), { "idempotency-key": key });

  const first = await place();
  expect(first.status()).toBe(201);
  const second = await place();
  expect(second.status()).toBe(200);
  const a = (await first.json()) as Order;
  const b = (await second.json()) as Order;
  expect(b.order_number).toBe(a.order_number);
  expect(a.status).toBe("paid");

  const orders = (await (await shopper.request.get("/api/v1/orders")).json()) as {
    items: Order[];
  };
  expect(orders.items).toHaveLength(1);
  expect((await getCart(shopper.request)).item_count).toBe(0);
  await shopper.request.dispose();
});

test("the same key with a different body is refused (409 idempotency_key_reused)", async ({
  playwright,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const { shopper, total } = await shopperWithCart(playwright, baseURL ?? "", item.product_id);
  const key = idempotencyKey();
  const headers = { "idempotency-key": key };
  expect((await send(shopper, "POST", "/api/v1/orders", orderBody(total), headers)).status()).toBe(
    201,
  );
  const changed = await send(shopper, "POST", "/api/v1/orders", orderBody(total, "declined"), headers);
  expect(changed.status()).toBe(409);
  expect(((await changed.json()) as Problem).code).toBe("idempotency_key_reused");
  await shopper.request.dispose();
});

test("an Idempotency-Key header is required and validated", async ({
  playwright,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  const { shopper, total } = await shopperWithCart(playwright, baseURL ?? "", item.product_id);
  const missing = await send(shopper, "POST", "/api/v1/orders", orderBody(total));
  expect(missing.status()).toBe(422);
  const tooShort = await send(shopper, "POST", "/api/v1/orders", orderBody(total), {
    "idempotency-key": "short",
  });
  expect(tooShort.status()).toBe(422);
  expect((await getCart(shopper.request)).item_count).toBe(1);
  await shopper.request.dispose();
});

test("a double click on Place order creates exactly one order", async ({
  signedInPage: page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  await addToCart({ request: page.context().request, baseURL: baseURL ?? "" }, item.product_id, 1);
  await prepareCheckout(page);
  await placeOrderButton(page).dblclick();
  await confirmedOrderNumber(page);

  const orders = (await (await page.context().request.get("/api/v1/orders")).json()) as {
    items: Order[];
  };
  expect(orders.items).toHaveLength(1);
  await page.goto("/account/orders");
  await expect(page.getByRole("list", { name: "Orders" }).getByRole("listitem")).toHaveCount(1);
});
