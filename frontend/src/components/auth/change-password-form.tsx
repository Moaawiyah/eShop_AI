"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { authApi } from "@/lib/auth/auth-api";
import {
  PASSWORD_MAX,
  PASSWORD_REQUIREMENTS,
  validateChangePassword,
} from "@/lib/auth/validation";

import { ErrorSummary } from "@/components/forms/error-summary";
import { FormField } from "@/components/forms/form-field";
import { formString } from "@/components/forms/form-data";
import { useAuthForm } from "./use-auth-form";

export function ChangePasswordForm() {
  const router = useRouter();
  const [changed, setChanged] = useState(false);
  const [state, bind] = useAuthForm({
    context: "change-password",
    read: (data) => ({
      current_password: formString(data, "current_password"),
      new_password: formString(data, "new_password"),
    }),
    validate: validateChangePassword,
    submit: async (values, form) => {
      setChanged(false);
      await authApi.changePassword(values);
      form.reset();
      setChanged(true);
    },
    onUnauthenticated: () => {
      router.replace("/sign-in?next=/account");
      router.refresh();
    },
  });
  const { failure, pending } = state;

  return (
    <form onSubmit={bind.onSubmit} noValidate className="max-w-md space-y-5">
      <ErrorSummary message={failure?.summary ?? null} />
      <div role="status">
        {changed ? (
          <p className="rounded-lg border border-primary/40 bg-primary/10 px-3 py-2 text-sm font-medium">
            Your password was changed. Other devices and browsers were signed
            out.
          </p>
        ) : null}
      </div>
      <FormField
        name="current_password"
        label="Current password"
        type="password"
        autoComplete="current-password"
        error={failure?.fields.current_password}
      />
      <FormField
        name="new_password"
        label="New password"
        type="password"
        autoComplete="new-password"
        maxLength={PASSWORD_MAX + 1}
        hint={PASSWORD_REQUIREMENTS}
        error={failure?.fields.new_password}
      />
      <Button type="submit" size="lg" disabled={pending} aria-busy={pending}>
        {pending ? "Changing password…" : "Change password"}
      </Button>
    </form>
  );
}
