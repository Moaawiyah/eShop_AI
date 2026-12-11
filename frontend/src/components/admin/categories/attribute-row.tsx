import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";

import { SelectInput } from "@/components/admin/select-input";
import { FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import type { AttributeDraft } from "@/lib/admin/attribute-editor";

const TYPES = [
  { value: "numeric", label: "Number" },
  { value: "text", label: "Text" },
  { value: "boolean", label: "Yes / No" },
];

const FLAGS = [
  { key: "filterable", label: "Filterable" },
  { key: "comparable", label: "Comparable" },
  { key: "required", label: "Required" },
] as const;

type AttributeRowProps = {
  index: number;
  count: number;
  attribute: AttributeDraft;
  errors: Record<string, string>;
  onChange: (patch: Partial<AttributeDraft>) => void;
  onMove: (delta: -1 | 1) => void;
  onRemove: () => void;
};

/** One attribute of the schema; reorder and remove sit beside its fields. */
export function AttributeRow({
  index,
  count,
  attribute,
  errors,
  onChange,
  onMove,
  onRemove,
}: AttributeRowProps) {
  const name = (field: string) => `attr-${index}-${field}`;
  return (
    <fieldset className="space-y-3 rounded-xl border p-4">
      <legend className="px-1 text-sm font-medium">
        Attribute {index + 1}
      </legend>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField
          name={name("key")}
          label="Key"
          autoComplete="off"
          value={attribute.key}
          error={errors[`${index}.key`]}
          onChange={(event) => onChange({ key: event.target.value })}
        />
        <FormField
          name={name("name")}
          label="Name"
          autoComplete="off"
          value={attribute.name}
          error={errors[`${index}.name`]}
          onChange={(event) => onChange({ name: event.target.value })}
        />
        <SelectInput
          id={`field-${name("type")}`}
          label="Type"
          value={attribute.data_type}
          options={TYPES}
          onChange={(value) =>
            onChange({ data_type: value as AttributeDraft["data_type"] })
          }
        />
        <FormField
          name={name("unit")}
          label="Unit (optional)"
          autoComplete="off"
          value={attribute.unit}
          error={errors[`${index}.unit`]}
          onChange={(event) => onChange({ unit: event.target.value })}
        />
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-2">
        {FLAGS.map(({ key, label }) => (
          <label key={key} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={attribute[key]}
              onChange={(event) => onChange({ [key]: event.target.checked })}
              className="size-4 accent-primary"
            />
            {label}
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={index === 0}
          onClick={() => onMove(-1)}
        >
          <ArrowUpIcon aria-hidden="true" /> Up
          <span className="sr-only"> (attribute {index + 1})</span>
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={index === count - 1}
          onClick={() => onMove(1)}
        >
          <ArrowDownIcon aria-hidden="true" /> Down
          <span className="sr-only"> (attribute {index + 1})</span>
        </Button>
        <Button
          type="button"
          variant="destructive"
          size="sm"
          onClick={onRemove}
        >
          Remove<span className="sr-only"> attribute {index + 1}</span>
        </Button>
      </div>
    </fieldset>
  );
}
