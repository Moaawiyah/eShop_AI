import { browserApi } from "@/lib/api/browser-client";
import type {
  Address,
  AddressCreate,
  AddressUpdate,
  Cart,
  Order,
  OrderDetail,
  PlaceOrderRequest,
  Profile,
  Wishlist,
} from "@/lib/api/models";

/** Browser-side commerce calls; the client adds the CSRF token. */

const item = (id: number) => `/api/v1/cart/items/${id}`;
const wish = (id: number) => `/api/v1/me/wishlist/${id}`;
const addr = (id: number) => `/api/v1/me/addresses/${id}`;

export const cartApi = {
  get: () => browserApi.get("/api/v1/cart"),
  setQuantity: (productId: number, quantity: number) =>
    browserApi.request<Cart>("PUT", item(productId), { body: { quantity } }),
  remove: (productId: number) =>
    browserApi.request<Cart>("DELETE", item(productId)),
  acknowledge: () =>
    browserApi.request<Cart>("POST", "/api/v1/cart/acknowledge-changes"),
};

export const wishlistApi = {
  list: () => browserApi.get("/api/v1/me/wishlist"),
  add: (productId: number) =>
    browserApi.request<Wishlist>("PUT", wish(productId)),
  remove: (productId: number) =>
    browserApi.request<Wishlist>("DELETE", wish(productId)),
  moveToCart: (productId: number) =>
    browserApi.request<Cart>("POST", `${wish(productId)}/move-to-cart`),
};

export const ordersApi = {
  /** One `idempotencyKey` per checkout attempt: retries reuse it. */
  place: (body: PlaceOrderRequest, idempotencyKey: string) =>
    browserApi.request<Order>("POST", "/api/v1/orders", {
      body,
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  cancel: (orderNumber: string) =>
    browserApi.request<OrderDetail>(
      "POST",
      `/api/v1/orders/${encodeURIComponent(orderNumber)}/cancel`,
    ),
};

export const profileApi = {
  update: (displayName: string) =>
    browserApi.request<Profile>("PATCH", "/api/v1/me", {
      body: { display_name: displayName },
    }),
};

export const addressApi = {
  list: () => browserApi.get("/api/v1/me/addresses"),
  create: (body: AddressCreate) =>
    browserApi.request<Address>("POST", "/api/v1/me/addresses", { body }),
  update: (id: number, body: AddressUpdate) =>
    browserApi.request<Address>("PATCH", addr(id), { body }),
  remove: (id: number) => browserApi.request<void>("DELETE", addr(id)),
};
