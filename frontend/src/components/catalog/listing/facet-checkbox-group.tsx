"use client";

import { pluralize } from "@/lib/format/plural";
import { useId } from "react";

import type { FacetValue } from "@/lib/api/models";
import { toggleValue } from "@/lib/catalog/listing-state";

type FacetCheckboxGroupProps = {
  legend: string;
  options: readonly FacetValue[];
  selected: readonly string[];
  onChange: (next: string[]) => void;
};

/** Multi-select facet; values within a facet are OR-ed by the API. */
export function FacetCheckboxGroup({
  legend,
  options,
  selected,
  onChange,
}: FacetCheckboxGroupProps) {
  const id = useId();
  if (options.length === 0) return null;
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 text-sm font-semibold">{legend}</legend>
      <ul className="space-y-1">
        {options.map((option) => {
          const checked = selected.includes(option.value);
          const disabled = option.count === 0 && !checked;
          const inputId = `${id}-${option.value}`;
          return (
            <li key={option.value}>
              <label
                htmlFor={inputId}
                className="flex min-h-8 cursor-pointer items-center gap-2 rounded-md px-1 text-sm has-[:disabled]:cursor-not-allowed has-[:disabled]:text-muted-foreground"
              >
                <input
                  id={inputId}
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  onChange={() =>
                    onChange(toggleValue([...selected], option.value))
                  }
                  className="size-4 shrink-0 accent-primary"
                />
                <span className="min-w-0 flex-1 break-words">
                  {option.label}
                </span>
                <span className="text-xs text-muted-foreground tabular-nums">
                  <span className="sr-only">, </span>
                  {option.count}
                  <span className="sr-only">
                    {` ${pluralize(option.count, "product")}`}
                  </span>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}
