"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useReauth } from "@/components/auth/reauth-provider";
import { rolesApi } from "@/lib/admin/api";
import { adminErrorMessage } from "@/lib/admin/messages";
import { ROLES, roleLabel } from "@/lib/admin/roles";
import type { AdminUser } from "@/lib/api/models";

/** Looks a user up by exact email, then grants the chosen role (roles add up). */
export function GrantRoleForm() {
  const router = useRouter();
  const reauth = useReauth();
  const [email, setEmail] = useState("");
  const [found, setFound] = useState<AdminUser | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [role, setRole] = useState("administrator");
  const [busy, setBusy] = useState(false);

  async function lookUp(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (busy || email.trim() === "") return;
    setBusy(true);
    setError(null);
    setNotice(null);
    setFound(null);
    try {
      setFound(await rolesApi.findByEmail(email.trim()));
    } catch (failure) {
      setError(adminErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function grant(user: AdminUser): Promise<void> {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await reauth(() => rolesApi.grantRole(user.id, role));
      setNotice(`${user.display_name} now holds the ${roleLabel(role)} role.`);
      setFound(null);
      setEmail("");
      router.refresh();
    } catch (failure) {
      setError(adminErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  const alreadyHeld = found?.roles.includes(role) ?? false;

  return (
    <section
      aria-labelledby="grant-heading"
      className="rounded-2xl border bg-card p-5"
    >
      <h2 id="grant-heading" className="text-lg font-semibold">
        Grant a role
      </h2>
      <form onSubmit={(event) => void lookUp(event)} className="mt-3">
        <label htmlFor="grant-email" className="text-sm font-medium">
          User email (exact match)
        </label>
        <div className="mt-1.5 flex flex-wrap gap-2">
          <Input
            id="grant-email"
            type="email"
            autoComplete="off"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            className="h-10 max-w-sm flex-1"
          />
          <Button type="submit" size="lg" className="h-10" disabled={busy}>
            Look up
          </Button>
        </div>
      </form>
      <fieldset className="mt-4">
        <legend className="text-sm font-medium">Role to grant</legend>
        <ul className="mt-1.5 space-y-2">
          {ROLES.map((info) => (
            <li key={info.value}>
              <label className="flex cursor-pointer items-start gap-2 text-sm">
                <input
                  type="radio"
                  name="grant-role"
                  value={info.value}
                  checked={role === info.value}
                  onChange={() => setRole(info.value)}
                  className="mt-1"
                />
                <span>
                  <span className="font-medium">{info.label}</span>
                  <span className="block text-muted-foreground">
                    {info.description}
                  </span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
      <div role="alert" className="mt-3 text-sm font-medium text-destructive">
        {error}
      </div>
      <div role="status" className="mt-3 text-sm font-medium text-success-text">
        {notice}
      </div>
      {found ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border p-3">
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{found.display_name}</p>
            <p className="truncate text-sm text-muted-foreground">
              {found.email}
            </p>
          </div>
          {alreadyHeld ? (
            <p className="text-sm text-muted-foreground">
              Already holds the {roleLabel(role)} role.
            </p>
          ) : (
            <Button
              type="button"
              size="lg"
              disabled={busy}
              onClick={() => void grant(found)}
            >
              Grant {roleLabel(role)}{" "}
              <span className="sr-only">to {found.display_name}</span>
            </Button>
          )}
        </div>
      ) : null}
    </section>
  );
}
