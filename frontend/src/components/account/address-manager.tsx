"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { CartStatus } from "@/components/cart/cart-status";
import { EmptyState } from "@/components/cart/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Address } from "@/lib/api/models";
import { addressApi } from "@/lib/commerce/api";
import { toPostalAddress } from "@/lib/commerce/address";
import { actionError } from "@/lib/commerce/messages";

import { AddressForm } from "./address-form";
import { AddressText } from "./address-text";
import { ConfirmAction } from "./confirm-action";

const LIMIT = 10;
type Mode = { kind: "new" } | { kind: "edit"; address: Address } | null;

export function AddressManager({ initial }: { initial: readonly Address[] }) {
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [mode, setMode] = useState<Mode>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const formBox = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (mode) formBox.current?.querySelector<HTMLElement>("input")?.focus();
  }, [mode]);

  async function reload(message: string): Promise<void> {
    setItems((await addressApi.list()).items);
    setStatus(message);
    setError(null);
  }

  function finish(message: string): Promise<void> {
    setMode(null);
    heading.current?.focus();
    return reload(message);
  }

  async function save(
    values: Parameters<typeof toPostalAddress>[0],
    isDefault: boolean,
  ): Promise<void> {
    const body = { ...toPostalAddress(values), is_default: isDefault };
    if (mode?.kind === "edit") {
      await addressApi.update(mode.address.id, body);
      return finish("Address updated.");
    }
    await addressApi.create(body);
    return finish("Address added.");
  }

  async function makeDefault(address: Address): Promise<void> {
    try {
      await addressApi.update(address.id, { is_default: true });
      await reload(`${address.full_name} is now your default address.`);
    } catch (failure) {
      setError(actionError(failure));
    }
  }

  const full = items.length >= LIMIT;
  return (
    <div className="space-y-6">
      <CartStatus status={status} error={error} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2
          ref={heading}
          tabIndex={-1}
          className="text-lg font-semibold outline-none"
        >
          Saved addresses ({items.length} of {LIMIT})
        </h2>
        <Button
          type="button"
          size="lg"
          disabled={full || mode !== null}
          onClick={() => setMode({ kind: "new" })}
        >
          Add address
        </Button>
      </div>
      {full ? (
        <p className="text-sm text-muted-foreground">
          You have reached the limit of {LIMIT} addresses. Delete one to add
          another.
        </p>
      ) : null}
      {mode ? (
        <div ref={formBox}>
          <AddressForm
            key={mode.kind === "edit" ? mode.address.id : "new"}
            address={mode.kind === "edit" ? mode.address : undefined}
            onSave={save}
            onCancel={() => setMode(null)}
            onUnauthenticated={() =>
              router.replace("/sign-in?next=/account/addresses")
            }
          />
        </div>
      ) : null}
      {items.length === 0 && !mode ? (
        <EmptyState
          title="No saved addresses"
          actionHref="/checkout"
          actionLabel="Go to checkout"
        >
          Add an address here, or save one while you check out.
        </EmptyState>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2" aria-label="Saved addresses">
          {items.map((address) => (
            <li
              key={address.id}
              className="flex flex-col gap-3 rounded-2xl border bg-card p-4 text-sm"
            >
              <div>
                <p className="flex flex-wrap items-center gap-2 font-medium">
                  {address.full_name}
                  {address.is_default ? <Badge>Default</Badge> : null}
                </p>
                <AddressText address={address} />
              </div>
              <div className="mt-auto flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="lg"
                  onClick={() => setMode({ kind: "edit", address })}
                >
                  Edit <span className="sr-only">{address.full_name}</span>
                </Button>
                {address.is_default ? null : (
                  <Button
                    type="button"
                    variant="outline"
                    size="lg"
                    onClick={() => void makeDefault(address)}
                  >
                    Set as default{" "}
                    <span className="sr-only">{address.full_name}</span>
                  </Button>
                )}
                <ConfirmAction
                  label="Delete"
                  target={address.full_name}
                  question={`Delete the address for ${address.full_name}?`}
                  confirmLabel="Yes, delete"
                  keepLabel="Keep address"
                  pendingLabel="Deleting…"
                  onConfirm={async () => {
                    await addressApi.remove(address.id);
                    await finish("Address deleted.");
                  }}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
