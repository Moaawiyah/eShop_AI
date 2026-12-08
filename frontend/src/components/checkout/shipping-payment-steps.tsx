import { RadioGroup } from "@/components/forms/choice-fields";
import { SimulatedPaymentNotice } from "@/components/payment/simulated-payment-notice";
import type { Cart, ShippingMethod } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";
import { SHIPPING_LABEL } from "@/lib/commerce/shipping";

type ShippingStepProps = {
  options: Cart["shipping_options"];
  method: ShippingMethod;
  onMethod: (method: ShippingMethod) => void;
};

export function ShippingStep({ options, method, onMethod }: ShippingStepProps) {
  return (
    <section aria-labelledby="shipping-heading" className="space-y-4">
      <h2 id="shipping-heading" className="text-lg font-semibold">
        Shipping method
      </h2>
      <RadioGroup
        name="shipping_method"
        legend="Choose a shipping method"
        value={method}
        onChange={(value) => onMethod(value as ShippingMethod)}
        options={options.map((option) => ({
          value: option.method,
          label: SHIPPING_LABEL[option.method],
          description:
            option.price_cents === 0 ? "Free" : formatUsd(option.price_cents),
        }))}
      />
    </section>
  );
}

const OUTCOME_OPTIONS = [
  {
    value: "approved",
    label: "Approved",
    description: "The simulated payment succeeds.",
  },
  {
    value: "declined",
    label: "Declined",
    description: "The simulated payment is declined.",
  },
  {
    value: "processing_error",
    label: "Processing error",
    description: "The simulated payment fails with a processing error.",
  },
] as const;

/** The payment section: the notice and a choice of the simulated result. */
export function PaymentStep({ error }: { error?: string }) {
  return (
    <section aria-labelledby="payment-heading" className="space-y-4">
      <h2 id="payment-heading" className="text-lg font-semibold">
        Payment
      </h2>
      <SimulatedPaymentNotice />
      <RadioGroup
        name="payment_outcome"
        legend="Choose the simulated payment result"
        defaultValue="approved"
        options={OUTCOME_OPTIONS}
      />
      {error ? (
        <p className="text-sm font-medium text-destructive">{error}</p>
      ) : null}
    </section>
  );
}
