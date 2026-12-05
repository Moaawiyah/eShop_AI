"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ErrorSummary } from "@/components/forms/error-summary";
import { formString } from "@/components/forms/form-data";
import { FormField } from "@/components/forms/form-field";
import { useForm } from "@/components/forms/use-form";
import { Button } from "@/components/ui/button";
import { profileApi } from "@/lib/commerce/api";
import { describeCommerceError } from "@/lib/commerce/messages";

const NAME_MAX = 80;

export function ProfileForm({ displayName }: { displayName: string }) {
  const router = useRouter();
  const [saved, setSaved] = useState(false);
  const [state, bind] = useForm({
    describe: describeCommerceError,
    read: (data) => formString(data, "display_name").trim(),
    validate: (name) =>
      name === ""
        ? {
            kind: "validation",
            summary: "Please correct the highlighted fields.",
            fields: { display_name: "Enter a display name." },
          }
        : name.length > NAME_MAX
          ? {
              kind: "validation",
              summary: "Please correct the highlighted fields.",
              fields: {
                display_name: `Use at most ${NAME_MAX} characters.`,
              },
            }
          : null,
    submit: async (name) => {
      setSaved(false);
      await profileApi.update(name);
      setSaved(true);
      router.refresh(); // the header shows the name
    },
    onUnauthenticated: () => router.replace("/sign-in?next=/account"),
  });
  const { failure, pending } = state;

  return (
    <form onSubmit={bind.onSubmit} noValidate className="max-w-md space-y-4">
      <ErrorSummary message={failure?.summary ?? null} />
      <div role="status">
        {saved ? (
          <p className="rounded-lg border border-primary/40 bg-primary/10 px-3 py-2 text-sm font-medium">
            Your display name was saved.
          </p>
        ) : null}
      </div>
      <FormField
        name="display_name"
        label="Display name"
        autoComplete="name"
        autoCapitalize="words"
        defaultValue={displayName}
        error={failure?.fields.display_name}
      />
      <Button type="submit" size="lg" disabled={pending} aria-busy={pending}>
        {pending ? "Saving…" : "Save name"}
      </Button>
    </form>
  );
}
