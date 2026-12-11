"use client";

import type { AdminProduct } from "@/lib/api/models";

import { StatusAction, type StatusActionProps } from "./status-action";

type Shared = Pick<StatusActionProps, "product" | "onChanged" | "onReload">;
type Definition = Pick<
  StatusActionProps,
  "target" | "label" | "description" | "destructive"
>;

const ACTIVATE: Definition = {
  target: "active",
  label: "Activate",
  description:
    "The product becomes visible in the storefront. It needs an active category, a positive price, an image and all required specifications.",
};
const ARCHIVE: Definition = {
  target: "archived",
  label: "Archive",
  description: "The product is hidden from the storefront.",
  destructive: true,
};
const RESTORE: Definition = {
  target: "draft",
  label: "Restore to draft",
  description: "The product returns to draft and stays hidden.",
};

const BY_STATUS: Record<AdminProduct["status"], Definition[]> = {
  draft: [ACTIVATE],
  active: [ARCHIVE],
  archived: [RESTORE, ACTIVATE],
};

/** The status changes the backend allows from the current status. */
export function ProductStatusActions(props: Shared) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Status">
      {BY_STATUS[props.product.status].map((definition) => (
        <StatusAction key={definition.target} {...props} {...definition} />
      ))}
    </div>
  );
}
