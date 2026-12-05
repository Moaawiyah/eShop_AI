"use client";

import { useId } from "react";

import type { FacetValue } from "@/lib/api/models";

type RatingFilterProps = {
  options: readonly FacetValue[];
  selected: number | null;
  onChange: (next: number | null) => void;
};

/** Single-choice minimum rating ("4 stars & up"). */
export function RatingFilter({
  options,
  selected,
  onChange,
}: RatingFilterProps) {
  const name = useId();
  if (options.length === 0) return null;
  const choices = [
    { value: "", label: "Any rating", count: null },
    ...options.map((o) => ({ value: o.value, label: o.label, count: o.count })),
  ];
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 text-sm font-semibold">Minimum rating</legend>
      <ul className="space-y-1">
        {choices.map((choice) => {
          const checked = String(selected ?? "") === choice.value;
          return (
            <li key={choice.value}>
              <label className="flex min-h-8 cursor-pointer items-center gap-2 rounded-md px-1 text-sm">
                <input
                  type="radio"
                  name={name}
                  checked={checked}
                  onChange={() =>
                    onChange(choice.value === "" ? null : Number(choice.value))
                  }
                  className="size-4 shrink-0 accent-primary"
                />
                <span className="flex-1">{choice.label}</span>
                {choice.count !== null ? (
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {choice.count}
                  </span>
                ) : null}
              </label>
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}
