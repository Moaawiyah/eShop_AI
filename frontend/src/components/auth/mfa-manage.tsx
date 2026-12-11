"use client";

import { useState, type FormEvent } from "react";

import { ConfirmAction } from "@/components/account/confirm-action";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authApi } from "@/lib/auth/auth-api";
import { cleanCode, mfaMessage } from "@/lib/auth/mfa";

import { useReauth } from "./reauth-provider";

/**
 * Two-factor authentication is on: regenerate recovery codes or turn it off.
 * Both are sensitive changes: when the server asks for a recent password or
 * code check, the re-authentication prompt appears and the action is retried.
 */
export function MfaManage({
  remaining,
  onRegenerated,
  onDisabled,
}: {
  remaining: number;
  onRegenerated: (recoveryCodes: string[]) => void;
  onDisabled: () => void;
}) {
  const reauth = useReauth();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function disable(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    const password = String(data.get("password") ?? "");
    const code = cleanCode(String(data.get("code") ?? ""));
    if (password === "" || code === "") {
      setError("Enter your password and a current code.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      await reauth(() => authApi.mfaDisable(password, code));
      onDisabled();
    } catch (failure) {
      setError(mfaMessage(failure));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-6">
      <p className="rounded-lg border border-primary/40 bg-primary/10 px-3 py-2 text-sm font-medium">
        Two-factor authentication is on. Recovery codes left: {remaining}.
      </p>
      <ConfirmAction
        label="Regenerate recovery codes"
        question="Replace your recovery codes? The old codes stop working."
        confirmLabel="Yes, replace them"
        keepLabel="Keep the old codes"
        pendingLabel="Replacing…"
        onConfirm={async () => {
          const issued = await reauth(() => authApi.mfaRegenerate());
          onRegenerated(issued.recovery_codes);
        }}
      />
      <form
        onSubmit={(event) => void disable(event)}
        noValidate
        className="max-w-md space-y-3 border-t pt-6"
      >
        <h3 className="font-semibold">Turn off two-factor authentication</h3>
        <label htmlFor="mfa-off-password" className="block text-sm font-medium">
          Password
        </label>
        <Input
          id="mfa-off-password"
          name="password"
          type="password"
          autoComplete="current-password"
        />
        <label htmlFor="mfa-off-code" className="block text-sm font-medium">
          Authentication or recovery code
        </label>
        <Input
          id="mfa-off-code"
          name="code"
          autoComplete="one-time-code"
          aria-describedby="mfa-off-error"
        />
        <div
          id="mfa-off-error"
          role="alert"
          className="text-sm font-medium text-destructive"
        >
          {error}
        </div>
        <Button
          type="submit"
          variant="destructive"
          size="lg"
          disabled={pending}
          aria-busy={pending}
        >
          {pending ? "Turning off…" : "Turn off"}
        </Button>
      </form>
    </div>
  );
}
