// AW-03 (retry a failed job), AC-024 (linked retry) and AC-047 (dead-letter retry and discard are
// audited), through the jobs UI. Failed jobs come from the real import path (see `failingCsv`), so
// no production handler has a test-only branch. The worker of the stack runs the jobs.
import AxeBuilder from "@axe-core/playwright";
import {
  expectNoSeriousViolations,
  useTheme,
  type Theme,
} from "../support/a11y";
import {
  failingCsv,
  importCsv,
  jobOf,
  waitForJob,
} from "../support/admin-jobs";
import { tag } from "../support/admin-data";
import { expect, test } from "../support/admin-fixtures";
import type { Page } from "@playwright/test";

const jobLink = (id: number) => ({ name: new RegExp(`^#${id}\\b`) });

async function failedJob(api: Parameters<typeof importCsv>[0], t: string) {
  const staged = await importCsv(
    api,
    failingCsv(t),
    `e2e-${t}`,
    `jobs-${t}.csv`,
  );
  await waitForJob(api, staged.jobId, "failed");
  return staged;
}

test("a failed job is retried from its details as a linked attempt; the original stays listed (AW-03, AC-024)", async ({
  page,
  api,
}) => {
  const t = tag();
  const { jobId } = await failedJob(api, t);

  await page.goto("/admin/jobs?status=failed&job_type=import_products");
  await expect(
    page.getByRole("heading", { name: "Jobs", level: 1 }),
  ).toBeVisible();
  await page.getByRole("link", jobLink(jobId)).click();
  await expect(page).toHaveURL(new RegExp(`/admin/jobs/${jobId}$`));
  await expect(
    page.getByRole("heading", { name: `Job #${jobId}`, level: 1 }),
  ).toBeVisible();
  await expect(page.getByText("In dead-letter queue").first()).toBeVisible();
  const attempts = page.getByRole("table", { name: "Attempts of this job" });
  await expect(attempts).toContainText("permanent_error");
  await expect(page.getByText(/Last error:/)).toContainText(
    "No row of the file could be imported",
  );
  await expectNoSeriousViolations(page);

  await page.getByRole("button", { name: "Retry job" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText("linked to this one");
  await dialog.getByRole("button", { name: "Retry job" }).click();
  await expect(page.getByText("Retried by")).toBeVisible();

  // The new job is linked to the original; both appear in the history.
  const retriedBy = (await jobOf(api, jobId)).retried_by as number[];
  expect(retriedBy).toHaveLength(1);
  const retryId = retriedBy[0]!;
  await waitForJob(api, retryId, "failed"); // the same file fails the same way
  await page.goto(`/admin/jobs/${retryId}`);
  await expect(page.getByText("Retry of")).toBeVisible();
  await expect(
    page.getByRole("link", { name: `#${jobId}`, exact: true }),
  ).toBeVisible();
  await page.goto("/admin/jobs?status=failed&job_type=import_products");
  await expect(page.getByRole("link", jobLink(jobId))).toBeVisible();
  await expect(page.getByRole("link", jobLink(retryId))).toBeVisible();
  await expect(page.getByText(`retry of #${jobId}`).first()).toBeVisible();

  // AC-047: exactly one audit entry for the retry, visible on the audit page.
  const retried = await jobOf(api, retryId);
  const importId = retried.import_id as number;
  await page.goto(`/admin/audit?action=import.retried&target_id=${importId}`);
  const rows = page
    .getByRole("table", { name: /Audit events/ })
    .locator("tbody tr");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("import.retried");
});

test("a dead-lettered job is discarded after confirmation and leaves one audit entry (AC-047)", async ({
  page,
  api,
}) => {
  const t = tag();
  const { jobId } = await failedJob(api, t);

  await page.goto("/admin/jobs/dead-letter");
  await expect(
    page.getByRole("heading", { name: "Dead-letter queue", level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("link", jobLink(jobId))).toBeVisible();
  await expectNoSeriousViolations(page);
  await page.getByRole("link", jobLink(jobId)).click();

  await page.getByRole("button", { name: "Discard job" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText("no longer be retried");
  await dialog.getByRole("button", { name: "Discard job" }).click();
  await expect
    .poll(async () => (await jobOf(api, jobId)).discarded_at, {
      timeout: 15_000,
    })
    .not.toBeNull();
  await expect(page.getByRole("button", { name: "Discard job" })).toHaveCount(
    0,
  );
  await expect(page.getByRole("button", { name: "Retry job" })).toHaveCount(0);

  await page.goto("/admin/jobs/dead-letter");
  await expect(page.getByRole("link", jobLink(jobId))).toHaveCount(0);
  // The record is kept in the history.
  await page.goto("/admin/jobs?status=failed&job_type=import_products");
  await expect(page.getByRole("link", jobLink(jobId))).toBeVisible();

  await page.goto(`/admin/audit?action=job.discard&target_id=${jobId}`);
  const rows = page
    .getByRole("table", { name: /Audit events/ })
    .locator("tbody tr");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("job.discard");
});

test("a job that does not exist shows the not-found page", async ({ page }) => {
  await page.goto("/admin/jobs/999999999");
  await expect(
    page.getByRole("heading", { name: "Page not found", level: 1 }),
  ).toBeVisible();
});

async function expectNoContrastViolations(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page })
    .withRules(["color-contrast"])
    .analyze();
  expect(
    violations.map((v) => v.nodes.map((n) => n.target.join(" "))),
    "colour-contrast violations",
  ).toEqual([]);
}

for (const theme of ["light", "dark"] as Theme[]) {
  test(`${theme}: hovered primary, destructive and outline buttons keep AA contrast`, async ({
    page,
    api,
  }) => {
    const { jobId } = await failedJob(api, tag());
    await useTheme(page, theme);
    await page.goto(`/admin/jobs/${jobId}`);
    const retry = page.getByRole("button", { name: "Retry job" });
    await retry.hover();
    await expectNoContrastViolations(page);
    await page.getByRole("button", { name: "Discard job" }).click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toBeVisible();
    for (const name of ["Discard job", "Cancel"]) {
      const button = dialog.getByRole("button", { name });
      await button.hover();
      await expectNoContrastViolations(page);
      await button.focus();
      await expectNoContrastViolations(page);
    }
  });
}

test("job types stay on one line in the history and the dead-letter queue", async ({
  page,
  api,
}) => {
  const { jobId } = await failedJob(api, tag());
  for (const path of [
    "/admin/jobs?status=failed&job_type=import_products",
    "/admin/jobs/dead-letter",
  ]) {
    await page.goto(path);
    const row = page
      .getByRole("row")
      .filter({ has: page.getByRole("link", jobLink(jobId)) });
    const cell = row.getByTestId("job-type");
    await expect(cell).toHaveText("import_products");
    const lines = await cell.evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return new Set(
        Array.from(range.getClientRects()).map((r) => Math.round(r.top)),
      ).size;
    });
    expect(lines, `${path}: type label wraps`).toBe(1);
  }
});
