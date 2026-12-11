"use client";

import { useState, type FormEvent } from "react";

import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authApi } from "@/lib/auth/auth-api";
import { cleanCode, mfaMessage } from "@/lib/auth/mfa";

type ReauthDialogProps = {
  open: boolean;
  /** True after a successful check, false when the user cancels. */
  onDone: (confirmed: boolean) => void;
};

/**
 * Asks for the password (or an authenticator or recovery code) again before a
 * sensitive change. The server decides what counts as recent; this only
 * collects the proof and never keeps it after submitting.
 */
export function ReauthDialog({ open, onDone }: ReauthDialogProps) {
  const [useCode, setUseCode] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function finish(confirmed: boolean): void {
    setError(null);
    setUseCode(false);
    onDone(confirmed);
  }

  async function submit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const value = String(new FormData(form).get("proof") ?? "");
    if (value.trim() === "") {
      setError(useCode ? "Enter a code." : "Enter your password.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      await authApi.reauthenticate(
        useCode ? { code: cleanCode(value) } : { password: value },
      );
      form.reset();
      finish(true);
    } catch (failure) {
      setError(mfaMessage(failure));
    } finally {
      setPending(false);
    }
  }

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !pending) finish(false);
      }}
    >
      <AlertDialogContent>
        <AlertDialogTitle>Confirm it is you</AlertDialogTitle>
        <AlertDialogDescription>
          {useCode
            ? "Enter a code from your authenticator app or a recovery code to continue."
            : "Enter your password to continue with this sensitive change."}
        </AlertDialogDescription>
        <form
          onSubmit={(event) => void submit(event)}
          noValidate
          className="space-y-3"
        >
          <label htmlFor="reauth-proof" className="text-sm font-medium">
            {useCode ? "Authentication or recovery code" : "Password"}
          </label>
          <Input
            key={useCode ? "code" : "password"}
            id="reauth-proof"
            name="proof"
            type={useCode ? "text" : "password"}
            autoComplete={useCode ? "one-time-code" : "current-password"}
            aria-invalid={error ? true : undefined}
            aria-describedby="reauth-error"
            autoFocus
          />
          <div
            id="reauth-error"
            role="alert"
            className="text-sm font-medium text-destructive"
          >
            {error}
          </div>
          <Button
            type="button"
            variant="link"
            className="h-auto px-0"
            disabled={pending}
            onClick={() => {
              setUseCode((value) => !value);
              setError(null);
            }}
          >
            {useCode ? "Use my password instead" : "Use a code instead"}
          </Button>
          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              size="lg"
              disabled={pending}
              onClick={() => finish(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              size="lg"
              disabled={pending}
              aria-busy={pending}
            >
              {pending ? "Checking…" : "Confirm"}
            </Button>
          </div>
        </form>
      </AlertDialogContent>
    </AlertDialog>
  );
}
