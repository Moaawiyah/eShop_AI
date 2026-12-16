"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import { validateForgotPassword } from "@/lib/auth/validation";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { useAuthForm } from "./use-auth-form";

/** The server answers 202 identically for every address, so this never says whether one exists. */
function Confirmation() {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <div role="status" className="space-y-4">
      <h2
        ref={heading}
        tabIndex={-1}
        className="text-lg font-semibold outline-none"
      >
        Check your email
      </h2>
      <p>
        If an account exists for that address, we have sent password reset
        instructions to it. The link works once and expires in 30 minutes.
      </p>
      <Button asChild size="lg" className="w-full">
        <Link href="/sign-in">Back to sign in</Link>
      </Button>
    </div>
  );
}

export function ForgotPasswordForm() {
  const [done, setDone] = useState(false);
  const [state, bind] = useAuthForm({
    context: "forgot-password",
    read: (data) => ({ email: formString(data, "email").trim() }),
    validate: validateForgotPassword,
    submit: async (values) => {
      await authApi.requestPasswordReset(values);
      setDone(true);
    },
  });
  const { failure, pending } = state;

  if (done) return <Confirmation />;

  return (
    <form onSubmit={bind.onSubmit} noValidate className="space-y-5">
      <ErrorSummary message={failure?.summary ?? null} />
      <FormField
        name="email"
        label="Email"
        type="email"
        autoComplete="email"
        inputMode="email"
        error={failure?.fields.email}
      />
      <Button
        type="submit"
        size="lg"
        className="w-full"
        disabled={pending}
        aria-busy={pending}
      >
        {pending ? "Sending…" : "Send reset link"}
      </Button>
      <p className="text-center text-sm text-muted-foreground">
        <Link
          href="/sign-in"
          className="font-medium text-primary underline underline-offset-4"
        >
          Back to sign in
        </Link>
      </p>
    </form>
  );
}
