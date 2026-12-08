import type { PostalAddress } from "@/lib/api/models";
import { countryName } from "@/lib/commerce/address";

/** A postal address as plain text lines (always output-encoded by React). */
export function AddressText({ address }: { address: PostalAddress }) {
  const region = address.region ? `, ${address.region}` : "";
  return (
    <span className="block break-words">
      <span className="block">{address.line1}</span>
      {address.line2 ? <span className="block">{address.line2}</span> : null}
      <span className="block">
        {address.city}
        {region} {address.postal_code}
      </span>
      <span className="block">{countryName(address.country_code)}</span>
    </span>
  );
}
