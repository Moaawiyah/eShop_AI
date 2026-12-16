"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import {
  PASSWORD_MAX,
  PASSWORD_REQUIREMENTS,
  validateResetPassword,
} from "@/lib/auth/validation";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { useAuthForm } from "./use-auth-form";

const subscribeNothing = () => () => {};
const TOKEN_PARAM = /^#token=([A-Za-z0-9_-]{16,128})$/;

/**
 * The token travels in the URL fragment, which browsers never send to servers or in
 * `Referer`. It is read once into memory and removed from the address bar and history.
 */
function useFragmentToken(): string | null | undefined {
  const cache = useRef<string | null | undefined>(undefined);
  const read = () => {
    if (cache.current === undefined) {
      const match = TOKEN_PARAM.exec(window.location.hash);
      window.history.replaceState(
        null,
        "",
        window.location.pathname + window.location.search,
      );
      cache.current = match ? match[1] : null;
    }
    return cache.current;
  };
  // The server (and hydration) renders "loading"; the browser snapshot is read once.
  return useSyncExternalStore(subscribeNothing, read, () => undefined);
}

function Done() {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <div role="status" className="space-y-4">
      <h2
        ref={heading}
        tabIndex={-1}
        className="text-lg font-semibold outline-none"
      >
        Password changed
      </h2>
      <p>Your password was changed and all devices were signed out.</p>
      <Button asChild size="lg" className="w-full">
        <Link href="/sign-in">Go to sign in</Link>
      </Button>
    </div>
  );
}

function InvalidLink() {
  return (
    <div role="alert" className="space-y-4">
      <p>This reset link is invalid or has expired.</p>
      <Button asChild size="lg" className="w-full">
        <Link href="/forgot-password">Request a new link</Link>
      </Button>
    </div>
  );
}

export function ResetPasswordForm() {
  const token = useFragmentToken();
  const [done, setDone] = useState(false);
  const [state, bind] = useAuthForm({
    context: "reset-password",
    read: (data) => ({ new_password: formString(data, "new_password") }),
    validate: validateResetPassword,
    submit: async (values) => {
      if (!token) return;
      await authApi.confirmPasswordReset({ token, ...values });
      setDone(true);
    },
  });
  const { failure, pending } = state;

  if (token === undefined) return <p role="status">Loading…</p>;
  if (token === null) return <InvalidLink />;
  if (done) return <Done />;

  return (
    <form onSubmit={bind.onSubmit} noValidate className="space-y-5">
      <ErrorSummary message={failure?.summary ?? null} />
      <FormField
        name="new_password"
        label="New password"
        type="password"
        autoComplete="new-password"
        maxLength={PASSWORD_MAX + 1}
        hint={PASSWORD_REQUIREMENTS}
        error={failure?.fields.new_password}
      />
      <Button
        type="submit"
        size="lg"
        className="w-full"
        disabled={pending}
        aria-busy={pending}
      >
        {pending ? "Saving…" : "Set new password"}
      </Button>
      <p className="text-center text-sm text-muted-foreground">
        <Link
          href="/forgot-password"
          className="font-medium text-primary underline underline-offset-4"
        >
          Request a new link
        </Link>
      </p>
    </form>
  );
}
