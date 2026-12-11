"use client";

import { useRouter } from "next/navigation";
import type { FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  parseAuditQuery,
  serializeAuditQuery,
  type AuditQuery,
} from "@/lib/admin/audit-query";

const FIELDS = [
  { name: "actor_id", label: "Actor ID", type: "text", key: "actorId" },
  { name: "action", label: "Action", type: "text", key: "action" },
  {
    name: "target_type",
    label: "Target type",
    type: "text",
    key: "targetType",
  },
  { name: "target_id", label: "Target ID", type: "text", key: "targetId" },
  { name: "from", label: "From (UTC date)", type: "date", key: "from" },
  { name: "to", label: "To (UTC date)", type: "date", key: "to" },
] as const;

/**
 * Filters live in the URL (`/admin/audit?action=...`): submitting navigates,
 * so a reload or a shared link keeps the state. Invalid values are dropped
 * by the same parser the page uses.
 */
export function AuditFilters({
  query,
  hideActor = false,
}: {
  query: AuditQuery;
  hideActor?: boolean;
}) {
  const fields = FIELDS.filter(
    ({ name }) => !(hideActor && name === "actor_id"),
  );
  const router = useRouter();

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const raw = Object.fromEntries(
      fields.map(({ name }) => [name, String(data.get(name) ?? "")]),
    );
    const search = serializeAuditQuery(parseAuditQuery(raw)); // page resets to 1
    router.push(search ? `/admin/audit?${search}` : "/admin/audit");
  }

  return (
    <form
      onSubmit={submit}
      aria-label="Audit filters"
      className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
    >
      {fields.map(({ name, label, type, key }) => (
        <div key={name} className="space-y-1.5">
          <label htmlFor={`audit-${name}`} className="text-sm font-medium">
            {label}
          </label>
          <Input
            id={`audit-${name}`}
            name={name}
            type={type}
            inputMode={name === "actor_id" ? "numeric" : undefined}
            autoComplete="off"
            defaultValue={query[key] ?? ""}
            className="h-10"
          />
        </div>
      ))}
      <div className="flex items-end gap-2">
        <Button type="submit" size="lg" className="h-10">
          Apply filters
        </Button>
        <Button
          asChild
          type="button"
          variant="outline"
          size="lg"
          className="h-10"
        >
          <a href="/admin/audit">Clear</a>
        </Button>
      </div>
    </form>
  );
}
