import { formString } from "@/components/forms/form-data";
import type { Address, PostalAddress } from "@/lib/api/models";
import type { FormFailure } from "@/lib/auth/form-errors";

/** A small fixed list keeps the control simple; the backend validates codes. */
export const COUNTRIES: readonly { code: string; name: string }[] = [
  { code: "US", name: "United States" },
  { code: "CA", name: "Canada" },
  { code: "GB", name: "United Kingdom" },
  { code: "IE", name: "Ireland" },
  { code: "DE", name: "Germany" },
  { code: "FR", name: "France" },
  { code: "ES", name: "Spain" },
  { code: "IT", name: "Italy" },
  { code: "NL", name: "Netherlands" },
  { code: "AU", name: "Australia" },
];

export const ADDRESS_FIELDS = [
  "full_name",
  "line1",
  "line2",
  "city",
  "region",
  "postal_code",
  "country_code",
] as const;

export type AddressValues = Record<(typeof ADDRESS_FIELDS)[number], string>;

const MAX_TEXT = 120;
const POSTAL = /^[A-Za-z0-9 -]{2,12}$/;
const REQUIRED: Readonly<Record<string, string>> = {
  full_name: "Enter the recipient's full name.",
  line1: "Enter the street address.",
  city: "Enter the city.",
  postal_code: "Enter the postal code.",
  country_code: "Choose a country.",
};

export function readAddress(data: FormData): AddressValues {
  const values = {} as AddressValues;
  for (const field of ADDRESS_FIELDS) {
    values[field] = formString(data, field).trim();
  }
  return values;
}

export function validateAddress(values: AddressValues): FormFailure | null {
  const fields: Record<string, string> = {};
  for (const [field, message] of Object.entries(REQUIRED)) {
    if (values[field as keyof AddressValues] === "") fields[field] = message;
  }
  for (const field of ADDRESS_FIELDS) {
    if (values[field].length > MAX_TEXT) {
      fields[field] = `Use at most ${MAX_TEXT} characters.`;
    }
  }
  if (!fields.postal_code && !POSTAL.test(values.postal_code)) {
    fields.postal_code =
      "Use 2 to 12 letters, digits, spaces or hyphens for the postal code.";
  }
  if (
    !fields.country_code &&
    !COUNTRIES.some((c) => c.code === values.country_code)
  ) {
    fields.country_code = "Choose a country from the list.";
  }
  return Object.keys(fields).length === 0
    ? null
    : {
        kind: "validation",
        summary: "Please correct the highlighted fields.",
        fields,
      };
}

/** The API body: empty optional fields are omitted. */
export function toPostalAddress(values: AddressValues): PostalAddress {
  return {
    full_name: values.full_name,
    line1: values.line1,
    line2: values.line2 || null,
    city: values.city,
    region: values.region || null,
    postal_code: values.postal_code,
    country_code: values.country_code,
  };
}

export function countryName(code: string): string {
  return COUNTRIES.find((c) => c.code === code)?.name ?? code;
}

export function addressDefaults(address?: Address): Partial<AddressValues> {
  return address
    ? {
        full_name: address.full_name,
        line1: address.line1,
        line2: address.line2 ?? "",
        city: address.city,
        region: address.region ?? "",
        postal_code: address.postal_code,
        country_code: address.country_code,
      }
    : { country_code: "US" };
}
