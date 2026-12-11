"use client";

import { useRouter } from "next/navigation";
import type { FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export type FilterField = {
  name: string;
  label: string;
  type: "text" | "date" | "select" | "number";
  value: string;
  options?: readonly { value: string; label: string }[];
};

export const SELECT_CLASS =
  "h-10 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30 dark:[&>option]:bg-background";

/**
 * Filters kept in the URL: submitting navigates to `basePath?...` (page
 * resets), so reloads and shared links keep the state. The page parses the
 * parameters again, so invalid values are dropped there.
 */
export function FilterForm({
  label,
  basePath,
  fields,
  extra,
}: {
  label: string;
  basePath: string;
  fields: readonly FilterField[];
  /** Parameters to keep that have no input (e.g. none by default). */
  extra?: Readonly<Record<string, string>>;
}) {
  const router = useRouter();

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const search = new URLSearchParams(extra);
    for (const { name } of fields) {
      const value = String(data.get(name) ?? "").trim();
      if (value) search.set(name, value);
    }
    const text = search.toString();
    router.push(text ? `${basePath}?${text}` : basePath);
  }

  return (
    <form
      onSubmit={submit}
      aria-label={label}
      className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
    >
      {fields.map((field) => {
        const id = `${basePath}-${field.name}`;
        return (
          <div key={field.name} className="space-y-1.5">
            <label htmlFor={id} className="text-sm font-medium">
              {field.label}
            </label>
            {field.type === "select" ? (
              <select
                id={id}
                name={field.name}
                defaultValue={field.value}
                className={SELECT_CLASS}
              >
                {field.options?.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            ) : (
              <Input
                id={id}
                name={field.name}
                type={field.type}
                inputMode={field.type === "number" ? "numeric" : undefined}
                autoComplete="off"
                defaultValue={field.value}
                className="h-10"
              />
            )}
          </div>
        );
      })}
      <div className="flex items-end gap-2">
        <Button type="submit" size="lg" className="h-10">
          Apply filters
        </Button>
        <Button asChild variant="outline" size="lg" className="h-10">
          <a href={basePath}>Clear</a>
        </Button>
      </div>
    </form>
  );
}
