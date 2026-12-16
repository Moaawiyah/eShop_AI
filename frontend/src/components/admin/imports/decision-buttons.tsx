"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { importsApi } from "@/lib/admin/api";
import { adminErrorMessage } from "@/lib/admin/messages";
import type { DuplicateCandidate, DuplicateDecision } from "@/lib/api/models";

/**
 * The two decisions on a probable duplicate. Nothing is merged: "Not a
 * duplicate" releases the row for a record retry, "Duplicate" keeps it skipped.
 * The current decision is marked and can be changed until a retry takes over.
 */
export function DecisionButtons({
  importId,
  candidate,
}: {
  importId: number;
  candidate: DuplicateCandidate;
}) {
  const router = useRouter();
  const [pending, setPending] = useState<DuplicateDecision | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);
  const locked = candidate.retried_by !== null;

  async function decide(decision: DuplicateDecision): Promise<void> {
    if (lock.current || candidate.status === decision) return;
    lock.current = true;
    setPending(decision);
    setError(null);
    try {
      await importsApi.decide(importId, candidate.id, decision);
      router.refresh();
    } catch (failure) {
      setError(adminErrorMessage(failure));
    } finally {
      lock.current = false;
      setPending(null);
    }
  }

  const options: readonly { decision: DuplicateDecision; label: string }[] = [
    { decision: "not_duplicate", label: "Not a duplicate" },
    { decision: "confirmed_duplicate", label: "Duplicate" },
  ];
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {options.map(({ decision, label }) => (
          <Button
            key={decision}
            type="button"
            size="lg"
            variant={candidate.status === decision ? "default" : "outline"}
            aria-pressed={candidate.status === decision}
            aria-label={`${label}, row ${candidate.row}`}
            disabled={locked || pending !== null}
            onClick={() => void decide(decision)}
          >
            {pending === decision ? "Saving…" : label}
          </Button>
        ))}
      </div>
      <div role="alert" className="text-sm font-medium text-destructive">
        {error}
      </div>
    </div>
  );
}
