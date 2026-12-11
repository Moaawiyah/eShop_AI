"use client";

import { useRouter } from "next/navigation";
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
import { useReauth } from "@/components/auth/reauth-provider";
import { rolesApi } from "@/lib/admin/api";
import { adminErrorMessage } from "@/lib/admin/messages";
import { roleLabel } from "@/lib/admin/roles";

type RevokeRoleDialogProps = {
  userId: number;
  displayName: string;
  role: string;
};

/** Confirmation before a role is revoked; failures stay visible in the dialog. */
export function RevokeRoleDialog({
  userId,
  displayName,
  role,
}: RevokeRoleDialogProps) {
  const router = useRouter();
  const reauth = useReauth();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);

  async function revoke(): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      await reauth(() => rolesApi.revokeRole(userId, role));
      setOpen(false);
      router.refresh();
    } catch (failure) {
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
        if (!next) setError(null);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button type="button" variant="destructive" size="sm">
          Revoke{" "}
          <span className="sr-only">
            {roleLabel(role)} from {displayName}
          </span>
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Revoke the {roleLabel(role)} role?</AlertDialogTitle>
        <AlertDialogDescription>
          {displayName} will lose back-office access and be signed out
          everywhere.
        </AlertDialogDescription>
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
              Keep role
            </Button>
          </AlertDialogCancel>
          <Button
            type="button"
            variant="destructive"
            size="lg"
            disabled={pending}
            aria-busy={pending}
            onClick={() => void revoke()}
          >
            {pending ? "Revoking…" : "Revoke role"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
