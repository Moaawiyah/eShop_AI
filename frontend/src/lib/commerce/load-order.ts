import "server-only";

import { notFound } from "next/navigation";

import { ApiError } from "@/lib/api/errors";
import type { OrderDetail } from "@/lib/api/models";

import { fetchOrder } from "./server";

const ORDER_NUMBER = /^[A-Za-z0-9-]{1,40}$/;

/** One order of the signed-in customer; unknown or foreign orders are a 404. */
export async function loadOrder(orderNumber: string): Promise<OrderDetail> {
  if (!ORDER_NUMBER.test(orderNumber)) notFound();
  try {
    return await fetchOrder(orderNumber);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }
}
