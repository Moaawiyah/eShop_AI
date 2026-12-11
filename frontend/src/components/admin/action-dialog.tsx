"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";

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
import { ApiError } from "@/lib/api/errors";
import { adminErrorMessage } from "@/lib/admin/messages";

type ActionDialogProps = {
  triggerLabel: ReactNode;
  triggerVariant?: "default" | "outline" | "destructive";
  triggerSize?: "sm" | "lg";
  title: string;
  description: ReactNode;
  confirmLabel: string;
  pendingLabel: string;
  cancelLabel?: string;
  destructive?: boolean;
  /** Extra form fields shown between the description and the buttons. */
  children?: ReactNode;
  /** False keeps the confirm button disabled (client-side validation). */
  canConfirm?: boolean;
  /** Error codes after which the user should reload (the data changed). */
  reloadOnCodes?: readonly string[];
  /** Runs the write; throw to show the error. The page refreshes on success. */
  run: () => Promise<unknown>;
  onClosed?: () => void;
};

/**
 * Confirmation dialog for a back-office write: pending state, a fixed error
 * message that stays in the dialog, an optional reload offer, and
 * `router.refresh()` after success.
 */
export function ActionDialog({
  triggerLabel,
  triggerVariant = "outline",
  triggerSize = "sm",
  title,
  description,
  confirmLabel,
  pendingLabel,
  cancelLabel = "Cancel",
  destructive = false,
  children,
  canConfirm = true,
  reloadOnCodes = [],
  run,
  onClosed,
}: ActionDialogProps) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const lock = useRef(false);

  function close(): void {
    setOpen(false);
    setError(null);
    setStale(false);
    onClosed?.();
  }

  async function confirm(): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      await run();
      close();
      router.refresh();
    } catch (failure) {
      setError(adminErrorMessage(failure));
      setStale(
        failure instanceof ApiError && reloadOnCodes.includes(failure.code),
      );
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
        if (next) setOpen(true);
        else close();
      }}
    >
      <AlertDialogTrigger asChild>
        <Button type="button" variant={triggerVariant} size={triggerSize}>
          {triggerLabel}
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{title}</AlertDialogTitle>
        <AlertDialogDescription>{description}</AlertDialogDescription>
        {children}
        <div role="alert" className="text-sm font-medium text-destructive">
          {error}
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel asChild>
            <Button
              type="button"
              variant="outline"
              size="lg"
              disabled={pending}
            >
              {cancelLabel}
            </Button>
          </AlertDialogCancel>
          {stale ? (
            <Button
              type="button"
              size="lg"
              onClick={() => {
                close();
                router.refresh();
              }}
            >
              Reload
            </Button>
          ) : (
            <Button
              type="button"
              variant={destructive ? "destructive" : "default"}
              size="lg"
              disabled={pending || !canConfirm}
              aria-busy={pending}
              onClick={() => void confirm()}
            >
              {pending ? pendingLabel : confirmLabel}
            </Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
