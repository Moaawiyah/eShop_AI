"use client";

import { useRef, useState } from "react";

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { catalogApi } from "@/lib/admin/api";
import { adminErrorMessage, isStaleRecord } from "@/lib/admin/messages";
import type { ProductStatus } from "@/lib/admin/product-query";
import type { AdminProduct } from "@/lib/api/models";

export type StatusActionProps = {
  product: AdminProduct;
  target: ProductStatus;
  label: string;
  description: string;
  destructive?: boolean;
  onChanged: (product: AdminProduct) => void;
  onReload: () => void;
};

/** One status change behind a confirmation; conflicts stay visible in the dialog. */
export function StatusAction({
  product,
  target,
  label,
  description,
  destructive = false,
  onChanged,
  onReload,
}: StatusActionProps) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const lock = useRef(false);

  async function confirm(): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    setStale(false);
    try {
      const changed = await catalogApi.setStatus(product.id, {
        status: target,
        updated_at: product.updated_at,
      });
      setOpen(false);
      onChanged(changed);
    } catch (failure) {
      setStale(isStaleRecord(failure));
      setError(adminErrorMessage(failure));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (pending) return;
        setOpen(next);
        if (!next) {
          setError(null);
          setStale(false);
        }
      }}
    >
      <AlertDialogTrigger asChild>
        <Button
          type="button"
          variant={destructive ? "destructive" : "outline"}
          size="lg"
        >
          {label}
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{label}?</AlertDialogTitle>
        <AlertDialogDescription>{description}</AlertDialogDescription>
        <div role="alert" className="text-sm font-medium text-destructive">
          {error}
        </div>
        {stale ? (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setOpen(false);
              onReload();
            }}
          >
            Reload the latest version
          </Button>
        ) : null}
        <AlertDialogFooter>
          <AlertDialogCancel asChild>
            <Button
              type="button"
              variant="outline"
              size="lg"
              disabled={pending}
            >
              Cancel
            </Button>
          </AlertDialogCancel>
          <Button
            type="button"
            variant={destructive ? "destructive" : "default"}
            size="lg"
            disabled={pending}
            aria-busy={pending}
            onClick={() => void confirm()}
          >
            {pending ? "Working…" : label}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
