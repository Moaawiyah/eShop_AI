"use client";

import { useRouter } from "next/navigation";
import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { importsApi } from "@/lib/admin/api";
import { adminErrorMessage } from "@/lib/admin/messages";
import type { ImportDryRun } from "@/lib/api/models";

import { DryRunReport } from "./dry-run-report";

type Phase = "idle" | "checking" | "ready" | "confirming";

/**
 * Upload, dry run, confirm. The file goes to the server unchanged; the
 * server validates it and writes nothing until the user confirms.
 */
export function ImportUpload() {
  const router = useRouter();
  const fileId = useId();
  const sourceId = useId();
  const hintId = useId();
  const lock = useRef(false);
  const [file, setFile] = useState<File | null>(null);
  const [source, setSource] = useState("file-import");
  const [phase, setPhase] = useState<Phase>("idle");
  const [report, setReport] = useState<ImportDryRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = phase === "checking" || phase === "confirming";

  async function check(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!file || lock.current) return;
    lock.current = true;
    setPhase("checking");
    setError(null);
    setReport(null);
    try {
      setReport(await importsApi.dryRun(file, source.trim()));
      setPhase("ready");
    } catch (failure) {
      setError(adminErrorMessage(failure));
      setPhase("idle");
    } finally {
      lock.current = false;
    }
  }

  async function confirm(): Promise<void> {
    if (!report || lock.current) return;
    lock.current = true;
    setPhase("confirming");
    setError(null);
    try {
      const job = await importsApi.confirm(report.upload_id);
      router.push(`/admin/imports/${job.id}`);
    } catch (failure) {
      setError(adminErrorMessage(failure));
      setPhase("ready");
    } finally {
      lock.current = false;
    }
  }

  const unchanged =
    report !== null &&
    report.summary.would_create + report.summary.would_update === 0;

  return (
    <div className="space-y-6">
      <form
        onSubmit={(event) => void check(event)}
        aria-label="Upload a product file"
        className="grid gap-4 rounded-2xl border bg-card p-5 sm:grid-cols-2"
      >
        <div className="space-y-1.5 sm:col-span-2">
          <label htmlFor={fileId} className="text-sm font-medium">
            Product file (CSV or JSON, up to 10 MB)
          </label>
          <Input
            id={fileId}
            type="file"
            accept=".csv,.json,text/csv,application/json"
            aria-describedby={hintId}
            disabled={busy}
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              setReport(null);
              setPhase("idle");
            }}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor={sourceId} className="text-sm font-medium">
            Source name
          </label>
          <Input
            id={sourceId}
            value={source}
            maxLength={40}
            pattern="[a-z0-9][a-z0-9_\-]{1,39}"
            disabled={busy}
            onChange={(event) => setSource(event.target.value)}
          />
        </div>
        <p id={hintId} className="self-end text-sm text-muted-foreground">
          Products are matched on source and external ID, so uploading the same
          file again updates them instead of duplicating them.
        </p>
        <div className="sm:col-span-2">
          <Button
            type="submit"
            size="lg"
            disabled={!file || busy}
            aria-busy={phase === "checking"}
          >
            {phase === "checking" ? "Checking…" : "Check file"}
          </Button>
        </div>
      </form>
      <div role="alert" className="text-sm font-medium text-destructive">
        {error}
      </div>
      {report ? (
        <>
          <DryRunReport report={report} />
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              size="lg"
              disabled={report?.summary.total_rows === 0 || busy}
              aria-busy={phase === "confirming"}
              onClick={() => void confirm()}
            >
              {phase === "confirming" ? "Starting…" : "Confirm import"}
            </Button>
            {unchanged ? (
              <span className="text-sm text-muted-foreground">
                Nothing would be created or updated; confirming records the run
                only.
              </span>
            ) : null}
          </div>
        </>
      ) : null}
    </div>
  );
}
