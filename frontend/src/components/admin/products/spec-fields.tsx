import { SelectInput } from "@/components/admin/select-input";
import { FormField } from "@/components/forms/form-field";
import type { EffectiveAttribute } from "@/lib/admin/catalog-tree";
import type { FormErrors } from "@/lib/admin/product-form";

type SpecFieldsProps = {
  attributes: readonly EffectiveAttribute[];
  values: Record<string, string>;
  errors: FormErrors;
  disabled: boolean;
  onChange: (key: string, value: string) => void;
};

const BOOLEAN_OPTIONS = [
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
];

/** One input per attribute of the category's (inherited + own) schema. */
export function SpecFields({
  attributes,
  values,
  errors,
  disabled,
  onChange,
}: SpecFieldsProps) {
  if (attributes.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        This category defines no specifications.
      </p>
    );
  }
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {attributes.map((attribute) => {
        const name = `spec.${attribute.key}`;
        const label = `${attribute.name}${attribute.unit ? ` (${attribute.unit})` : ""}${attribute.required ? " (required)" : ""}`;
        const value = values[attribute.key] ?? "";
        const hint = attribute.inheritedFrom
          ? `Inherited from ${attribute.inheritedFrom}`
          : undefined;
        return attribute.data_type === "boolean" ? (
          <div key={attribute.key}>
            <SelectInput
              id={`field-${name}`}
              label={label}
              value={value}
              placeholder="Not set"
              options={BOOLEAN_OPTIONS}
              error={errors[name]}
              disabled={disabled}
              onChange={(next) => onChange(attribute.key, next)}
            />
            {hint ? (
              <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
            ) : null}
          </div>
        ) : (
          <FormField
            key={attribute.key}
            name={name}
            label={label}
            autoComplete="off"
            inputMode={attribute.data_type === "numeric" ? "decimal" : "text"}
            value={value}
            error={errors[name]}
            hint={hint}
            disabled={disabled}
            onChange={(event) => onChange(attribute.key, event.target.value)}
          />
        );
      })}
    </div>
  );
}
