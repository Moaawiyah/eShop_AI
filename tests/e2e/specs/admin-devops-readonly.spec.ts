// SHOP-082 (PR #126, PRD section 5): the DevOps Operator reads imports, price sync, price history and
// jobs, and only the Administrator writes. The UI hides the write controls; the server refuses the
// writes with 403 `permission_denied` (CSRF token, Origin and a staff session are all present, so
// the refusal comes from authorization). The account is registered with a random password and then
// given only the `devops_operator` role with the operator command; nothing secret is committed.
import type { Browser, Page } from "@playwright/test";

import {
  expectNoSeriousViolations,
  useTheme,
  type Theme,
} from "../support/a11y";
import { createCategory, tag } from "../support/admin-data";
import { grantRole } from "../support/admin-account";
import {
  customerPage,
  expect,
  test,
  type AdminWho,
} from "../support/admin-fixtures";
import {
  csvOf,
  failingCsv,
  importCsv,
  waitForJob,
} from "../support/admin-jobs";
import { ANONYMOUS, registerViaApi } from "../support/api";
import { send } from "../support/commerce";
import { newCustomer } from "../support/env";

test.describe.configure({ timeout: 180_000 });

type Seed = { importId: number; failedJobId: number; failedImportId: number };

/** An import holding a row error and a probable duplicate, plus a dead-lettered failed import. */
async function seed(api: AdminWho): Promise<Seed> {
  const category = await createCategory(api);
  const t = tag();
  const source = `e2e-${t}`;
  const header = "external_id,name,brand,category,price_cents,gtin,mpn";
  const brand = `Brand${t}`;
  const file = (...rows: string[]) => [header, ...rows].join("\n") + "\n";
  const first = await importCsv(
    api,
    file(
      `${t}-1,Acme ${t} Pro Laptop 15 Inch,${brand},${category.slug},100000,,A${t}`,
    ),
    source,
    `ro-a-${t}.csv`,
  );
  await waitForJob(api, first.jobId, "succeeded");
  const second = await importCsv(
    api,
    file(
      `${t}-10,Acme ${t} Pro Laptop 15 Inch 2026,${brand},${category.slug},99000,,B${t}1`,
      `${t}-11,Broken ${t},${brand},${category.slug},12.50,,B${t}2`,
    ),
    `${source}-b`,
    `ro-b-${t}.csv`,
  );
  await waitForJob(api, second.jobId, "partially_succeeded");
  const failed = await importCsv(
    api,
    failingCsv(t),
    `e2e-${t}-f`,
    `ro-f-${t}.csv`,
  );
  await waitForJob(api, failed.jobId, "failed");
  return {
    importId: second.importId,
    failedJobId: failed.jobId,
    failedImportId: failed.importId,
  };
}

/** A browser page signed in as a fresh user whose only role is the DevOps Operator. */
async function signedInDevops(
  browser: Browser,
  anonymousRequest: Parameters<typeof registerViaApi>[0],
  baseURL: string,
): Promise<Page> {
  const user = newCustomer();
  await registerViaApi(anonymousRequest, baseURL, user);
  await grantRole(user.email, "devops_operator");
  return customerPage(browser, baseURL, user);
}

const WRITE_CONTROLS = [
  "Check file",
  "Confirm import",
  "Retry import",
  "Retry failed records",
  "Retry job",
  "Discard job",
  "Run sync now",
  "Approve",
  "Reject",
  "Duplicate",
  "Not a duplicate",
];

async function expectNoWriteControls(page: Page): Promise<void> {
  for (const name of WRITE_CONTROLS) {
    await expect(
      page.getByRole("button", { name }),
      `button "${name}"`,
    ).toHaveCount(0);
  }
  await expect(page.getByLabel(/Product file/), "upload field").toHaveCount(0);
}

test("a DevOps Operator reads imports, price sync, price history and jobs, and cannot write", async ({
  browser,
  playwright,
  api,
  baseURL,
}) => {
  const base = baseURL ?? "";
  const data = await seed(api);
  const anonymous = await playwright.request.newContext({
    baseURL: base,
    storageState: ANONYMOUS,
  });
  const devops = await signedInDevops(browser, anonymous, base);
  await anonymous.dispose();
  const who: AdminWho = { request: devops.context().request, baseURL: base };

  // Landing page and navigation: partial roles go to their first section.
  await devops.goto("/admin");
  await expect(devops).toHaveURL(/\/admin\/imports$/);
  await expect(
    devops.getByRole("heading", { name: "Imports", level: 1 }),
  ).toBeVisible();
  const nav = devops.getByRole("navigation", { name: "Admin", exact: true });
  for (const label of ["Imports", "Price sync", "Price history", "Jobs"]) {
    await expect(
      nav.getByRole("link", { name: label, exact: true }),
    ).toBeVisible();
  }
  for (const label of [
    "Dashboard",
    "Products",
    "Orders",
    "Customers",
    "Audit",
    "Roles",
  ]) {
    await expect(
      nav.getByRole("link", { name: label, exact: true }),
    ).toHaveCount(0);
  }

  // Imports: list and details are readable, without upload or confirm controls.
  await expectNoWriteControls(devops);
  await devops.goto(`/admin/imports/${data.importId}`);
  await expect(
    devops.getByRole("heading", { name: `Import #${data.importId}`, level: 1 }),
  ).toBeVisible();
  await expect(devops.getByRole("table", { name: "Row errors" })).toContainText(
    "price_cents",
  );
  await expect(
    devops.getByRole("heading", { name: "Probable duplicates", exact: true }),
  ).toBeVisible();
  await expect(
    devops.getByRole("table", { name: /Row \d+/ }).first(),
    "the held duplicate is listed",
  ).toBeVisible();
  await expectNoWriteControls(devops);

  // A failed import: no retry controls either.
  await devops.goto(`/admin/imports/${data.failedImportId}`);
  await expect(
    devops.getByText("Failed", { exact: true }).first(),
  ).toBeVisible();
  await expectNoWriteControls(devops);

  // Price sync: runs and approvals are readable; run and decision controls are absent.
  await devops.goto("/admin/price-sync");
  await expect(
    devops.getByRole("heading", { name: "Price sync", level: 1 }),
  ).toBeVisible();
  await expect(
    devops
      .getByRole("table", { name: "Price sync runs, newest first" })
      .or(devops.getByText("No sync has run yet")),
  ).toBeVisible();
  await devops.goto("/admin/price-sync?status=pending");
  await expect(
    devops
      .getByRole("table", { name: "Price changes, newest first" })
      .or(devops.getByText("No price changes found")),
  ).toBeVisible();
  await expectNoWriteControls(devops);

  await devops.goto("/admin/price-history");
  await expect(
    devops.getByRole("heading", { name: "Price history", level: 1 }),
  ).toBeVisible();

  // Jobs: history and a failed job's details are readable; retry and discard are absent.
  await devops.goto(`/admin/jobs/${data.failedJobId}`);
  await expect(
    devops.getByRole("heading", { name: `Job #${data.failedJobId}`, level: 1 }),
  ).toBeVisible();
  await expect(devops.getByText("In dead-letter queue").first()).toBeVisible();
  await expectNoWriteControls(devops);

  // The server refuses the same writes (CSRF token + Origin sent; a read in the same context works).
  expect(
    (await who.request.get(`/api/v1/admin/imports/${data.importId}`)).status(),
  ).toBe(200);
  const writes: {
    path: string;
    data?: unknown;
    headers?: Record<string, string>;
  }[] = [
    {
      path: `/api/v1/admin/imports/dry-runs?${new URLSearchParams({ filename: "x.csv", source: "e2e-denied" })}`,
      data: Buffer.from(
        "external_id,name,brand,category,price_cents,gtin,mpn\n",
      ),
      headers: { "content-type": "text/csv" },
    },
    { path: "/api/v1/admin/imports", data: { upload_id: 1 } },
    { path: `/api/v1/admin/imports/${data.failedImportId}/retry` },
    { path: `/api/v1/admin/imports/${data.importId}/retry-records` },
    {
      path: `/api/v1/admin/imports/${data.importId}/duplicates/1/decision`,
      data: { decision: "confirmed_duplicate" },
    },
    { path: "/api/v1/admin/price-sync/runs" },
    { path: "/api/v1/admin/price-sync/approvals/1/approve" },
    { path: "/api/v1/admin/price-sync/approvals/1/reject" },
    { path: `/api/v1/admin/jobs/${data.failedJobId}/retry` },
    { path: `/api/v1/admin/jobs/${data.failedJobId}/discard` },
  ];
  for (const { path, data: body, headers } of writes) {
    const response = await send(who, "POST", path, body, headers);
    expect(response.status(), `POST ${path}`).toBe(403);
    const problem = (await response.json()) as { code: string };
    expect(problem.code, `POST ${path}`).toBe("permission_denied");
  }
  // Nothing changed: the failed job was neither retried nor discarded.
  const job = (await (
    await who.request.get(`/api/v1/admin/jobs/${data.failedJobId}`)
  ).json()) as {
    retried_by: number[];
    discarded_at: string | null;
  };
  expect(job.retried_by).toEqual([]);
  expect(job.discarded_at).toBeNull();
  await devops.context().close();
});

for (const theme of ["light", "dark"] as Theme[]) {
  test(`${theme}: the read-only pages have no serious accessibility violations for a DevOps Operator`, async ({
    browser,
    playwright,
    api,
    baseURL,
  }) => {
    const base = baseURL ?? "";
    const data = await seed(api);
    const anonymous = await playwright.request.newContext({
      baseURL: base,
      storageState: ANONYMOUS,
    });
    const devops = await signedInDevops(browser, anonymous, base);
    await anonymous.dispose();
    await useTheme(devops, theme);
    for (const path of [
      "/admin/imports",
      `/admin/imports/${data.importId}`,
      "/admin/price-sync",
      "/admin/price-history",
      "/admin/jobs",
      `/admin/jobs/${data.failedJobId}`,
    ]) {
      await devops.goto(path);
      await expect(devops.getByRole("heading", { level: 1 })).toBeVisible();
      await expectNoSeriousViolations(devops);
    }
    await devops.context().close();
  });
}
