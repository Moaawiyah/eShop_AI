"use client";

import { AddressFields } from "@/components/forms/address-fields";
import { ErrorSummary } from "@/components/forms/error-summary";
import { useForm } from "@/components/forms/use-form";
import { Button } from "@/components/ui/button";
import type { Address } from "@/lib/api/models";
import {
  addressDefaults,
  readAddress,
  validateAddress,
} from "@/lib/commerce/address";
import { describeCommerceError } from "@/lib/commerce/messages";

type AddressFormProps = {
  /** The address being edited; absent when adding. */
  address?: Address;
  onSave: (
    values: ReturnType<typeof readAddress>,
    isDefault: boolean,
  ) => Promise<void>;
  onCancel: () => void;
  onUnauthenticated: () => void;
};

/** Add or edit one saved address (the cancel button returns focus upstream). */
export function AddressForm({
  address,
  onSave,
  onCancel,
  onUnauthenticated,
}: AddressFormProps) {
  const [state, bind] = useForm({
    describe: describeCommerceError,
    read: (data) => ({
      values: readAddress(data),
      isDefault: data.get("is_default") === "on",
    }),
    validate: ({ values }) => validateAddress(values),
    submit: ({ values, isDefault }) => onSave(values, isDefault),
    onUnauthenticated,
  });
  const { failure, pending } = state;
  const title = address ? "Edit address" : "Add address";

  return (
    <form
      onSubmit={bind.onSubmit}
      noValidate
      aria-label={title}
      className="space-y-4 rounded-2xl border bg-card p-5"
    >
      <h2 className="text-lg font-semibold">{title}</h2>
      <ErrorSummary message={failure?.summary ?? null} />
      <AddressFields
        defaults={addressDefaults(address)}
        errors={failure?.fields}
      />
      <div className="flex items-center gap-2">
        <input
          id="field-is_default"
          name="is_default"
          type="checkbox"
          defaultChecked={address?.is_default ?? false}
          className="size-4 accent-primary"
        />
        <label htmlFor="field-is_default" className="text-sm font-medium">
          Make this my default address
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="lg" disabled={pending} aria-busy={pending}>
          {pending ? "Saving…" : "Save address"}
        </Button>
        <Button
          type="button"
          variant="outline"
          size="lg"
          disabled={pending}
          onClick={onCancel}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}
