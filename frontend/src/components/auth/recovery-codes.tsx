"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";

/**
 * Shows freshly issued recovery codes exactly once. The parent drops them from
 * memory when the user confirms they are saved.
 */
export function RecoveryCodes({
  codes,
  onSaved,
}: {
  codes: readonly string[];
  onSaved: () => void;
}) {
  const [copied, setCopied] = useState<"yes" | "no" | "failed">("no");

  async function copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(codes.join("\n"));
      setCopied("yes");
    } catch {
      setCopied("failed");
    }
  }

  return (
    <section
      aria-labelledby="recovery-heading"
      className="space-y-4 rounded-xl border bg-card p-4"
    >
      <h3 id="recovery-heading" className="font-semibold">
        Your recovery codes
      </h3>
      <p
        role="note"
        className="rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm"
      >
        Save these codes now. They are shown only once. Each code works a single
        time if you lose access to your authenticator app.
      </p>
      <ul
        aria-label="Recovery codes"
        className="grid gap-2 font-mono text-sm sm:grid-cols-2"
      >
        {codes.map((code) => (
          <li key={code} className="rounded-md bg-muted px-3 py-1.5">
            {code}
          </li>
        ))}
      </ul>
      <div role="status" className="text-sm text-muted-foreground">
        {copied === "yes" ? "Copied to the clipboard." : null}
        {copied === "failed"
          ? "Copying failed. Select the codes by hand."
          : null}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="lg"
          onClick={() => void copy()}
        >
          Copy codes
        </Button>
        <Button type="button" size="lg" onClick={onSaved}>
          I have saved these codes
        </Button>
      </div>
    </section>
  );
}
