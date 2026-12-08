"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import {
  DISPLAY_NAME_MAX,
  PASSWORD_MAX,
  PASSWORD_REQUIREMENTS,
  validateRegister,
} from "@/lib/auth/validation";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { useAuthForm } from "./use-auth-form";

/**
 * The server answers 202 identically for new and existing emails, so the
 * confirmation never says whether the account already existed.
 */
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
        Registration received
      </h2>
      <p>
        If this email can be used, your account is ready — sign in to continue.
      </p>
      <Button asChild size="lg" className="w-full">
        <Link href="/sign-in">Go to sign in</Link>
      </Button>
    </div>
  );
}

export function RegisterForm() {
  const [done, setDone] = useState(false);
  const [state, bind] = useAuthForm({
    context: "register",
    read: (data) => ({
      email: formString(data, "email").trim(),
      display_name: formString(data, "display_name").trim(),
      password: formString(data, "password"),
    }),
    validate: validateRegister,
    submit: async (values) => {
      await authApi.register(values);
      setDone(true);
    },
  });
  const { failure, pending } = state;

  if (done) return <Confirmation />;

  return (
    <form onSubmit={bind.onSubmit} noValidate className="space-y-5">
      <ErrorSummary message={failure?.summary ?? null} />
      <FormField
        name="display_name"
        label="Name"
        autoComplete="name"
        maxLength={DISPLAY_NAME_MAX}
        error={failure?.fields.display_name}
      />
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
        autoComplete="new-password"
        maxLength={PASSWORD_MAX + 1}
        hint={PASSWORD_REQUIREMENTS}
        error={failure?.fields.password}
      />
      <Button
        type="submit"
        size="lg"
        className="w-full"
        disabled={pending}
        aria-busy={pending}
      >
        {pending ? "Creating account…" : "Create account"}
      </Button>
      <p className="text-center text-sm text-muted-foreground">
        Already registered?{" "}
        <Link
          href="/sign-in"
          className="font-medium text-primary underline underline-offset-4"
        >
          Sign in
        </Link>
      </p>
    </form>
  );
}
