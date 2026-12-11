"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { MfaEnrollment } from "@/lib/api/models";
import { authApi } from "@/lib/auth/auth-api";
import { cleanCode, mfaMessage } from "@/lib/auth/mfa";

/** `ABCD EFGH ...`: easier to type from the screen than 32 unbroken characters. */
function groups(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

/**
 * Enrollment: password (re-authentication), then the secret as an `otpauth`
 * link and a manual key, then a first code to activate. No QR library is
 * used: the link opens most authenticator apps and the key can be typed. The
 * secret lives in component state only until activation and is never stored.
 */
export function MfaEnroll({
  onActivated,
}: {
  onActivated: (recoveryCodes: string[]) => void;
}) {
  const [enrollment, setEnrollment] = useState<MfaEnrollment | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(
    event: FormEvent<HTMLFormElement>,
    action: (value: string) => Promise<void>,
  ): Promise<void> {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const value = String(new FormData(form).get("value") ?? "");
    if (value.trim() === "") {
      setError("This field is required.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      await action(value);
      form.reset();
    } catch (failure) {
      setError(mfaMessage(failure));
    } finally {
      setPending(false);
    }
  }

  if (enrollment === null) {
    return (
      <form
        onSubmit={(event) =>
          void run(event, async (password) =>
            setEnrollment(await authApi.mfaEnroll(password)),
          )
        }
        noValidate
        className="max-w-md space-y-3"
      >
        <label htmlFor="mfa-password" className="text-sm font-medium">
          Confirm your password to start
        </label>
        <Input
          id="mfa-password"
          name="value"
          type="password"
          autoComplete="current-password"
          aria-describedby="mfa-enroll-error"
        />
        <div
          id="mfa-enroll-error"
          role="alert"
          className="text-sm font-medium text-destructive"
        >
          {error}
        </div>
        <Button type="submit" size="lg" disabled={pending} aria-busy={pending}>
          {pending ? "Starting…" : "Set up two-factor authentication"}
        </Button>
      </form>
    );
  }
  return (
    <div className="max-w-md space-y-4">
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          Add the account to your authenticator app:{" "}
          <a
            href={enrollment.otpauth_uri}
            className="font-medium text-primary underline underline-offset-4"
          >
            open in authenticator app
          </a>
          , or enter this key by hand.
        </li>
        <li>Enter the 6-digit code the app shows to finish.</li>
      </ol>
      <p className="rounded-lg bg-muted px-3 py-2 font-mono text-sm break-all">
        <span className="sr-only">Setup key: </span>
        {groups(enrollment.secret)}
      </p>
      <form
        onSubmit={(event) =>
          void run(event, async (code) => {
            const issued = await authApi.mfaConfirm(cleanCode(code));
            setEnrollment(null);
            onActivated(issued.recovery_codes);
          })
        }
        noValidate
        className="space-y-3"
      >
        <label htmlFor="mfa-code" className="text-sm font-medium">
          Authentication code
        </label>
        <Input
          id="mfa-code"
          name="value"
          inputMode="numeric"
          autoComplete="one-time-code"
          aria-describedby="mfa-confirm-error"
        />
        <div
          id="mfa-confirm-error"
          role="alert"
          className="text-sm font-medium text-destructive"
        >
          {error}
        </div>
        <Button type="submit" size="lg" disabled={pending} aria-busy={pending}>
          {pending ? "Checking…" : "Activate"}
        </Button>
      </form>
    </div>
  );
}
