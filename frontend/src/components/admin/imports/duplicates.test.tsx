import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Loaded } from "@/lib/admin/load";
import { ApiError } from "@/lib/api/errors";
import type {
  DuplicateCandidate,
  DuplicateList,
  ImportDetail,
  ImportDryRun,
} from "@/lib/api/models";

import { DryRunReport } from "./dry-run-report";
import { DuplicateReview } from "./duplicate-review";
import { ImportDetailView } from "./import-detail";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  decide: vi.fn(),
  retryRecords: vi.fn(),
  retry: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ importsApi: api }));

beforeEach(() => vi.clearAllMocks());

const candidate: DuplicateCandidate = {
  id: 11,
  row: 2,
  status: "pending",
  score: 0.874,
  incoming: {
    external_id: "ext-<b>1</b>",
    name: "<img src=x onerror=alert(1)> Acme Pro Laptop 15 Inch 2026",
    brand: "Acme",
    price_cents: 99_900,
  },
  existing: {
    product_id: 4,
    sku: "ACME-1",
    name: "Acme Pro Laptop 15 Inch",
    price_cents: 109_900,
  },
  decided_by: null,
  decided_at: null,
  retried_by: null,
};
const pagination = { page: 1, page_size: 10, total_items: 1, total_pages: 1 };
const list = (
  items: DuplicateCandidate[],
  extra: Partial<DuplicateList> = {},
): Loaded<DuplicateList> => ({
  ok: true,
  data: {
    items,
    pending: items.filter((i) => i.status === "pending").length,
    releasable: 0,
    pagination,
    ...extra,
  },
});
const show = (duplicates: Loaded<DuplicateList>, canWrite = true) =>
  render(
    <DuplicateReview
      importId={3}
      duplicates={duplicates}
      canWrite={canWrite}
      hrefFor={(page) => `?dpage=${page}`}
    />,
  );

describe("DuplicateReview", () => {
  it("compares the row with the existing product as plain text", () => {
    const { container } = show(list([candidate]));
    const table = screen.getByRole("table", { name: "Row 2" });
    expect(within(table).getByText("Acme Pro Laptop 15 Inch")).toBeVisible();
    expect(within(table).getByText("$999.00")).toBeInTheDocument();
    expect(within(table).getByText("$1,099.00")).toBeInTheDocument();
    expect(screen.getByText("Similarity 87%")).toBeInTheDocument();
    expect(
      screen.getByText("1 waiting for a decision.", { exact: false }),
    ).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
  });

  it("records a decision through the API and refreshes", async () => {
    api.decide.mockResolvedValue({ ...candidate, status: "not_duplicate" });
    const user = userEvent.setup();
    show(list([candidate]));
    await user.click(
      screen.getByRole("button", { name: "Not a duplicate, row 2" }),
    );
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith(3, 11, "not_duplicate"),
    );
    expect(router.refresh).toHaveBeenCalled();
  });

  it("shows a fixed message when the decision is refused", async () => {
    api.decide.mockRejectedValue(
      new ApiError({
        status: 409,
        code: "duplicate_decision_locked",
        title: "Decision is final",
        detail: "x",
        correlationId: "corr-1",
      }),
    );
    const user = userEvent.setup();
    show(list([candidate]));
    await user.click(screen.getByRole("button", { name: "Duplicate, row 2" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A retry already took over this record",
    );
    expect(router.refresh).not.toHaveBeenCalled();
  });

  it("marks the current decision, ignores it again and locks retried rows", async () => {
    const user = userEvent.setup();
    const { rerender } = show(
      list([{ ...candidate, status: "confirmed_duplicate" }]),
    );
    const current = screen.getByRole("button", { name: "Duplicate, row 2" });
    expect(current).toHaveAttribute("aria-pressed", "true");
    await user.click(current);
    expect(api.decide).not.toHaveBeenCalled();
    rerender(
      <DuplicateReview
        importId={3}
        duplicates={list([
          { ...candidate, status: "not_duplicate", retried_by: 8 },
        ])}
        canWrite
        hrefFor={() => "?"}
      />,
    );
    expect(
      screen.getByRole("button", { name: "Not a duplicate, row 2" }),
    ).toBeDisabled();
    expect(screen.getByRole("link", { name: "Retried in #8" })).toHaveAttribute(
      "href",
      "/admin/imports/8",
    );
  });

  it("hides the decisions without write permission", () => {
    show(list([candidate]), false);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("has an empty and an error state", () => {
    const empty = list([], {
      pagination: { ...pagination, total_items: 0, total_pages: 0 },
    });
    const { rerender } = show(empty);
    expect(screen.getByText("No probable duplicates")).toBeInTheDocument();
    rerender(
      <DuplicateReview
        importId={3}
        duplicates={{
          ok: false,
          message: "Could not load.",
          correlationId: "abc",
        }}
        canWrite
        hrefFor={() => "?"}
      />,
    );
    expect(screen.getByText("Could not load.")).toBeInTheDocument();
  });
});

const detail: ImportDetail = {
  id: 3,
  job_id: 9,
  status: "partially_succeeded",
  source: "file-import",
  filename: "products.csv",
  sha256: "abc",
  requested_by: 1,
  total_rows: 4,
  counts: { created: 2, updated: 0, skipped: 1, failed: 1 },
  retry_of: null,
  created_at: "2026-12-16T10:00:00Z",
  started_at: null,
  finished_at: null,
  attempts: [],
  max_attempts: 5,
  last_error: null,
  retried_by: [],
  can_retry: false,
};
const noErrors = {
  ok: true as const,
  data: { items: [], pagination: { ...pagination, total_items: 0 } },
};

describe("Retry failed records", () => {
  it("calls the API for the failed records of the import", async () => {
    api.retryRecords.mockResolvedValue({ created: true });
    const user = userEvent.setup();
    render(
      <ImportDetailView
        job={detail}
        errors={noErrors}
        duplicates={list([candidate])}
        canWrite
      />,
    );
    await user.click(
      screen.getByRole("button", { name: "Retry failed records" }),
    );
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(
      "Rows that already succeeded are not touched",
    );
    await user.click(
      within(dialog).getByRole("button", { name: "Retry records" }),
    );
    await waitFor(() => expect(api.retryRecords).toHaveBeenCalledWith(3));
  });

  it("is offered for released rows, and hidden when nothing is left or read-only", () => {
    const clean = { ...detail, counts: { ...detail.counts, failed: 0 } };
    const view = (
      job: ImportDetail,
      duplicates: Loaded<DuplicateList>,
      canWrite = true,
    ) => (
      <ImportDetailView
        job={job}
        errors={noErrors}
        duplicates={duplicates}
        canWrite={canWrite}
      />
    );
    const { rerender } = render(view(clean, list([candidate])));
    expect(
      screen.queryByRole("button", { name: "Retry failed records" }),
    ).toBeNull();
    rerender(view(clean, list([candidate], { releasable: 1 })));
    expect(
      screen.getByRole("button", { name: "Retry failed records" }),
    ).toBeInTheDocument();
    rerender(view({ ...detail, retried_by: [5] }, list([candidate])));
    expect(
      screen.queryByRole("button", { name: "Retry failed records" }),
    ).toBeNull();
    rerender(view(detail, list([candidate]), false));
    expect(
      screen.queryByRole("button", { name: "Retry failed records" }),
    ).toBeNull();
    rerender(view({ ...detail, status: "running" }, list([candidate])));
    expect(
      screen.queryByRole("button", { name: "Retry failed records" }),
    ).toBeNull();
  });
});

describe("DryRunReport probable duplicates", () => {
  it("lists the rows an import would hold for review", () => {
    const report = {
      upload_id: 1,
      filename: "p.csv",
      file_format: "csv",
      source: "feed-b",
      sha256: "a",
      summary: {
        total_rows: 1,
        valid_rows: 1,
        would_create: 0,
        would_update: 0,
        would_skip: 0,
        duplicate_rows: 0,
        invalid_rows: 0,
        probable_duplicate_rows: 1,
      },
      issues: [],
      issues_truncated: false,
      unknown_columns: [],
      probable_duplicates: [
        {
          row: 2,
          name: "Acme Pro Laptop 15 Inch 2026",
          candidate_sku: "ACME-1",
          candidate_name: "Acme Pro Laptop 15 Inch",
          score: 0.9,
        },
      ],
    } satisfies ImportDryRun;
    render(<DryRunReport report={report} />);
    const table = screen.getByRole("table", { name: "Rows held for review" });
    expect(within(table).getByText("90%")).toBeInTheDocument();
    expect(screen.getByText("Held for review")).toBeInTheDocument();
  });
});
