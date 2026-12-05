import type { ShippingMethod } from "@/lib/api/models";

export const SHIPPING_LABEL: Readonly<Record<ShippingMethod, string>> = {
  standard: "Standard shipping",
  express: "Express shipping",
};
