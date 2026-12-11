"use client";

import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import { cleanCode } from "@/lib/auth/mfa";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { useAuthForm } from "./use-auth-form";

/**
 * The second sign-in step for back-office accounts with two-factor
 * authentication: a TOTP code or a one-time recovery code. The server keeps
 * the pending sign-in for about five minutes; when it expires the form
 * returns to the password step.
 */
export function MfaSignInStep({
  next,
  onExpired,
}: {
  next: string;
  onExpired: () => void;
}) {
  const router = useRouter();
  const [state, bind] = useAuthForm({
    context: "mfa",
    read: (data) => ({ code: cleanCode(formString(data, "code")) }),
    validate: ({ code }) =>
      code === ""
        ? {
            kind: "validation",
            summary: "Enter the code from your authenticator app.",
            fields: { code: "Enter a code." },
          }
        : null,
    submit: async ({ code }) => {
      await authApi.mfaVerify(code);
      router.replace(next);
      router.refresh();
      return "keep-pending";
    },
    onUnauthenticated: onExpired,
  });
  const { failure, pending } = state;

  return (
    <form onSubmit={bind.onSubmit} noValidate className="space-y-5">
      <p className="text-sm text-muted-foreground">
        Enter the 6-digit code from your authenticator app, or one of your
        recovery codes.
      </p>
      <ErrorSummary message={failure?.summary ?? null} />
      <FormField
        name="code"
        label="Authentication or recovery code"
        autoComplete="one-time-code"
        inputMode="text"
        error={failure?.fields.code}
      />
      <Button
        type="submit"
        size="lg"
        className="w-full"
        disabled={pending}
        aria-busy={pending}
      >
        {pending ? "Verifying…" : "Verify and sign in"}
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="lg"
        className="w-full"
        disabled={pending}
        onClick={onExpired}
      >
        Back to sign in
      </Button>
    </form>
  );
}
