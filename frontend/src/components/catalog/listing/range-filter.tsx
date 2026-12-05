"use client";

import { useId, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

type RangeFilterProps = {
  legend: string;
  /** Short unit shown before the inputs, for example `$` or `GB`. */
  unit?: string;
  min: string;
  max: string;
  placeholderMin?: string;
  placeholderMax?: string;
  /** Whether a non-empty text is a valid bound. */
  isValid: (text: string) => boolean;
  invalidMessage: string;
  /** Called with trimmed bounds (null when empty) once they validate. */
  onApply: (min: string | null, max: string | null) => void;
};

/** Min/max inputs applied explicitly (Enter or the Apply button). */
export function RangeFilter(props: RangeFilterProps) {
  const id = useId();
  const [min, setMin] = useState(props.min);
  const [max, setMax] = useState(props.max);
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    const low = min.trim();
    const high = max.trim();
    if ((low && !props.isValid(low)) || (high && !props.isValid(high))) {
      setError(props.invalidMessage);
      return;
    }
    if (low && high && Number(low) > Number(high)) {
      setError("The minimum must not be higher than the maximum.");
      return;
    }
    setError(null);
    props.onApply(low || null, high || null);
  }

  const errorId = `${id}-error`;
  return (
    <form onSubmit={submit} noValidate>
      <fieldset className="min-w-0">
        <legend className="mb-2 text-sm font-semibold">{props.legend}</legend>
        <div className="flex items-end gap-2">
          {(
            [
              ["min", "Min", min, setMin, props.placeholderMin],
              ["max", "Max", max, setMax, props.placeholderMax],
            ] as const
          ).map(([name, label, value, set, placeholder]) => (
            <div key={name} className="min-w-0 flex-1">
              <label
                htmlFor={`${id}-${name}`}
                className="text-xs text-muted-foreground"
              >
                {label}
                {props.unit ? ` (${props.unit})` : ""}
              </label>
              <Input
                id={`${id}-${name}`}
                inputMode="decimal"
                autoComplete="off"
                value={value}
                placeholder={placeholder}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                onChange={(event) => set(event.target.value)}
              />
            </div>
          ))}
          <Button type="submit" variant="secondary" className="h-9">
            Apply
          </Button>
        </div>
        {error ? (
          <p
            id={errorId}
            role="alert"
            className="mt-1 text-xs text-destructive"
          >
            {error}
          </p>
        ) : null}
      </fieldset>
    </form>
  );
}
