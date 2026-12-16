"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import { validateSignIn } from "@/lib/auth/validation";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { MfaSignInStep } from "./mfa-sign-in-step";
import { useAuthForm } from "./use-auth-form";

/** `next` is already validated by the server page (`safeNextPath`). */
export function SignInForm({ next }: { next: string }) {
  const router = useRouter();
  const [needsCode, setNeedsCode] = useState(false);
  const [state, bind] = useAuthForm({
    context: "sign-in",
    read: (data) => ({
      email: formString(data, "email").trim(),
      password: formString(data, "password"),
    }),
    validate: validateSignIn,
    submit: async (values) => {
      const result = await authApi.signIn(values);
      if (result.mfa_required) {
        setNeedsCode(true);
        return;
      }
      router.replace(next);
      router.refresh();
      return "keep-pending";
    },
  });
  const { failure, pending } = state;

  if (needsCode) {
    return <MfaSignInStep next={next} onExpired={() => setNeedsCode(false)} />;
  }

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
      <FormField
        name="password"
        label="Password"
        type="password"
        autoComplete="current-password"
        error={failure?.fields.password}
      />
      <p className="text-sm">
        <Link
          href="/forgot-password"
          className="font-medium text-primary underline underline-offset-4"
        >
          Forgot your password?
        </Link>
      </p>
      <Button
        type="submit"
        size="lg"
        className="w-full"
        disabled={pending}
        aria-busy={pending}
      >
        {pending ? "Signing in…" : "Sign in"}
      </Button>
      <p className="text-center text-sm text-muted-foreground">
        New here?{" "}
        <Link
          href="/register"
          className="font-medium text-primary underline underline-offset-4"
        >
          Create an account
        </Link>
      </p>
    </form>
  );
}
