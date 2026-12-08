import { MAX_QUANTITY } from "@/lib/commerce/messages";

type QuantitySelectProps = {
  id: string;
  label: string;
  value: number;
  onChange: (quantity: number) => void;
  disabled?: boolean;
  /** Visually hide the label (cart rows name the product instead). */
  hideLabel?: boolean;
};

/** Quantity 1 to 10 (a current value above that stays selectable). */
export function QuantitySelect({
  id,
  label,
  value,
  onChange,
  disabled,
  hideLabel,
}: QuantitySelectProps) {
  const top = Math.max(MAX_QUANTITY, value);
  return (
    <div className="flex items-center gap-2">
      <label
        htmlFor={id}
        className={hideLabel ? "sr-only" : "text-sm font-medium"}
      >
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
        className="h-9 rounded-lg border border-input bg-background px-2 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 md:text-sm"
      >
        {Array.from({ length: top }, (_, index) => index + 1).map((n) => (
          <option key={n} value={n}>
            {n}
          </option>
        ))}
      </select>
    </div>
  );
}
