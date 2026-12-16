import { expect } from "@playwright/test";

import type { AdminWho } from "./admin-fixtures";
import { send } from "./commerce";

const HEADER = "external_id,name,brand,category,price_cents,gtin,mpn";

export type ImportRow = {
  externalId: string;
  name: string;
  category: string;
  priceCents: number;
};

export const csvOf = (rows: ImportRow[]): string =>
  [
    HEADER,
    ...rows.map(
      (r) =>
        `${r.externalId},${r.name},E2E Brand,${r.category},${r.priceCents},,${r.externalId}-mpn`,
    ),
  ].join("\n") + "\n";

export type Staged = { importId: number; jobId: number };

/** Upload, dry-run and confirm a CSV through the API; the stack's worker runs the job. */
export async function importCsv(
  who: AdminWho,
  csv: string,
  source: string,
  filename: string,
): Promise<Staged> {
  const dry = await send(
    who,
    "POST",
    `/api/v1/admin/imports/dry-runs?${new URLSearchParams({ filename, source })}`,
    Buffer.from(csv),
    { "content-type": "text/csv" },
  );
  expect(dry.status(), await dry.text()).toBe(201);
  const { upload_id } = (await dry.json()) as { upload_id: number };
  const confirmed = await send(who, "POST", "/api/v1/admin/imports", {
    upload_id,
  });
  expect(confirmed.status(), await confirmed.text()).toBe(202);
  const job = (await confirmed.json()) as { id: number; job_id: number };
  return { importId: job.id, jobId: job.job_id };
}

/**
 * A deterministic permanent failure with no test-only code path: a valid file whose rows all name a
 * category that does not exist. The dry run accepts it (the category is checked when the job writes),
 * the job writes nothing, fails permanently and moves to the dead-letter queue.
 */
export const failingCsv = (t: string): string =>
  csvOf([
    {
      externalId: `${t}-1`,
      name: `Failing ${t}`,
      category: "no-such-category",
      priceCents: 100,
    },
  ]);

type JobJson = {
  status: string;
  in_dead_letter_queue: boolean;
  discarded_at: string | null;
};

export async function jobOf(
  who: AdminWho,
  jobId: number,
): Promise<JobJson & Record<string, unknown>> {
  const response = await who.request.get(`/api/v1/admin/jobs/${jobId}`);
  expect(response.status()).toBe(200);
  return (await response.json()) as JobJson & Record<string, unknown>;
}

/** Waits (the worker polls every couple of seconds) until the job has reached `status`. */
export async function waitForJob(
  who: AdminWho,
  jobId: number,
  status: string,
): Promise<void> {
  await expect
    .poll(async () => (await jobOf(who, jobId)).status, {
      timeout: 60_000,
      intervals: [1000],
    })
    .toBe(status);
}
