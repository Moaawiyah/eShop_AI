"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import { validateSignIn } from "@/lib/auth/validation";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { useAuthForm } from "./use-auth-form";

/** `next` is already validated by the server page (`safeNextPath`). */
export function SignInForm({ next }: { next: string }) {
  const router = useRouter();
  const [state, bind] = useAuthForm({
    context: "sign-in",
    read: (data) => ({
      email: formString(data, "email").trim(),
      password: formString(data, "password"),
    }),
    validate: validateSignIn,
    submit: async (values) => {
      await authApi.signIn(values);
      router.replace(next);
      router.refresh();
      return "keep-pending";
    },
  });
  const { failure, pending } = state;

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
