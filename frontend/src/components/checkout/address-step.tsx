import { AddressFields } from "@/components/forms/address-fields";
import { RadioGroup } from "@/components/forms/choice-fields";
import { AddressText } from "@/components/account/address-text";
import type { Address } from "@/lib/api/models";

type AddressStepProps = {
  addresses: readonly Address[];
  choice: string;
  onChoice: (choice: string) => void;
  errors: Readonly<Record<string, string>>;
};

/** Pick a saved address or type a new one (no data is kept in state). */
export function AddressStep({
  addresses,
  choice,
  onChoice,
  errors,
}: AddressStepProps) {
  return (
    <section aria-labelledby="address-heading" className="space-y-4">
      <h2 id="address-heading" className="text-lg font-semibold">
        Shipping address
      </h2>
      {addresses.length > 0 ? (
        <RadioGroup
          name="address_choice"
          legend="Choose an address"
          value={choice}
          onChange={onChoice}
          options={[
            ...addresses.map((address) => ({
              value: String(address.id),
              label: address.full_name,
              description: <AddressText address={address} />,
            })),
            { value: "new", label: "Use a new address" },
          ]}
        />
      ) : null}
      {choice === "new" ? <AddressFields errors={errors} /> : null}
    </section>
  );
}
