import { COUNTRIES, type AddressValues } from "@/lib/commerce/address";

import { SelectField } from "./choice-fields";
import { FormField } from "./form-field";

type AddressFieldsProps = {
  defaults?: Partial<AddressValues>;
  errors?: Readonly<Record<string, string>>;
};

const COUNTRY_OPTIONS = COUNTRIES.map((c) => ({
  value: c.code,
  label: c.name,
}));

/** The postal address inputs shared by checkout and the address book. */
export function AddressFields({
  defaults = {},
  errors = {},
}: AddressFieldsProps) {
  const common = { autoCapitalize: "words", spellCheck: false } as const;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="sm:col-span-2">
        <FormField
          name="full_name"
          label="Full name"
          autoComplete="name"
          defaultValue={defaults.full_name}
          error={errors.full_name}
          {...common}
        />
      </div>
      <div className="sm:col-span-2">
        <FormField
          name="line1"
          label="Address line 1"
          autoComplete="address-line1"
          defaultValue={defaults.line1}
          error={errors.line1}
          {...common}
        />
      </div>
      <div className="sm:col-span-2">
        <FormField
          name="line2"
          label="Address line 2 (optional)"
          autoComplete="address-line2"
          defaultValue={defaults.line2}
          error={errors.line2}
          {...common}
        />
      </div>
      <FormField
        name="city"
        label="City"
        autoComplete="address-level2"
        defaultValue={defaults.city}
        error={errors.city}
        {...common}
      />
      <FormField
        name="region"
        label="State or region (optional)"
        autoComplete="address-level1"
        defaultValue={defaults.region}
        error={errors.region}
        {...common}
      />
      <FormField
        name="postal_code"
        label="Postal code"
        autoComplete="postal-code"
        defaultValue={defaults.postal_code}
        error={errors.postal_code}
        {...common}
      />
      <SelectField
        name="country_code"
        label="Country"
        autoComplete="country"
        options={COUNTRY_OPTIONS}
        defaultValue={defaults.country_code ?? "US"}
        error={errors.country_code}
      />
    </div>
  );
}
