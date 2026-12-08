import "server-only";

import { cache } from "react";

import { serverApiForRequest } from "@/lib/api/server-client";

/**
 * Authenticated server reads (the request's cookie is forwarded). They read
 * cookies, so callers sit inside a Suspense boundary; `cache` dedupes them
 * within one request.
 */

export const fetchCart = cache(async () =>
  (await serverApiForRequest()).get("/api/v1/cart"),
);

export const fetchWishlist = cache(async () =>
  (await serverApiForRequest()).get("/api/v1/me/wishlist"),
);

export const fetchAddresses = cache(async () =>
  (await serverApiForRequest()).get("/api/v1/me/addresses"),
);

export const fetchOrders = cache(async (page: number) =>
  (await serverApiForRequest()).get("/api/v1/orders", { query: { page } }),
);

export const fetchOrder = cache(async (orderNumber: string) =>
  (await serverApiForRequest()).get("/api/v1/orders/{order_number}", {
    path: { order_number: orderNumber },
  }),
);
