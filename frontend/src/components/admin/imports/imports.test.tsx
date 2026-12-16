import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Loaded } from "@/lib/admin/load";
import { ApiError } from "@/lib/api/errors";
import type {
  DuplicateList,
  ImportDetail,
  ImportDryRun,
  ImportErrorList,
  ImportJob,
  ImportList,
} from "@/lib/api/models";

import { ImportDetailView } from "./import-detail";
import { ImportUpload } from "./import-upload";
import { ImportsView } from "./imports-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  dryRun: vi.fn(),
  confirm: vi.fn(),
  retry: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ importsApi: api }));

beforeEach(() => vi.clearAllMocks());

const report: ImportDryRun = {
  upload_id: 7,
  filename: "products.csv",
  file_format: "csv",
  source: "file-import",
  sha256: "abc",
  summary: {
    total_rows: 4,
    valid_rows: 2,
    would_create: 2,
    would_update: 0,
    would_skip: 0,
    duplicate_rows: 1,
    invalid_rows: 1,
    probable_duplicate_rows: 0,
  },
  probable_duplicates: [],
  issues: [
    {
      row: 3,
      kind: "invalid",
      field: "gtin",
      reason: "gtin check digit or length is invalid",
    },
    {
      row: 4,
      kind: "duplicate",
      field: "gtin",
      reason: "Same GTIN as row 2 of this file.",
    },
    {
      row: 5,
      kind: "invalid",
      field: "name",
      reason: "<img src=x onerror=alert(1)>",
    },
  ],
  issues_truncated: false,
  unknown_columns: ["colour"],
};

const job: ImportJob = {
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
  started_at: "2026-12-16T10:00:05Z",
  finished_at: "2026-12-16T10:00:09Z",
};

const csvFile = () => new File(["a,b\n"], "products.csv", { type: "text/csv" });

describe("ImportUpload", () => {
  it("shows the dry-run table, escapes imported text and confirms", async () => {
    api.dryRun.mockResolvedValue(report);
    api.confirm.mockResolvedValue(job);
    const user = userEvent.setup();
    render(<ImportUpload />);
    expect(screen.getByRole("button", { name: "Check file" })).toBeDisabled();
    await user.upload(screen.getByLabelText(/Product file/), csvFile());
    await user.click(screen.getByRole("button", { name: "Check file" }));
    const table = await screen.findByRole("table", {
      name: "Rows with problems and duplicates",
    });
    expect(api.dryRun).toHaveBeenCalledWith(expect.any(File), "file-import");
    expect(within(table).getAllByRole("row")).toHaveLength(4);
    expect(within(table).getByText("Duplicate")).toBeInTheDocument();
    expect(table.querySelector("img")).toBeNull(); // shown as text, never HTML
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
    expect(screen.getByText(/Ignored columns: colour/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm import" }));
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/admin/imports/3"),
    );
    expect(api.confirm).toHaveBeenCalledWith(7);
  });

  it("shows a fixed message when the server refuses the file", async () => {
    api.dryRun.mockRejectedValue(
      new ApiError({
        status: 415,
        code: "import_file_type_unsupported",
        title: "t",
        detail: "d",
      }),
    );
    const user = userEvent.setup();
    render(<ImportUpload />);
    await user.upload(screen.getByLabelText(/Product file/), csvFile());
    await user.click(screen.getByRole("button", { name: "Check file" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /\.csv or \.json/,
    );
    expect(screen.queryByRole("button", { name: "Confirm import" })).toBeNull();
  });

  it("notes that nothing would change but still allows the run", async () => {
    api.dryRun.mockResolvedValue({
      ...report,
      summary: { ...report.summary, would_create: 0 },
    });
    const user = userEvent.setup();
    render(<ImportUpload />);
    await user.upload(screen.getByLabelText(/Product file/), csvFile());
    await user.click(screen.getByRole("button", { name: "Check file" }));
    expect(
      await screen.findByRole("button", { name: "Confirm import" }),
    ).toBeEnabled();
    expect(screen.getByText(/Nothing would be created/)).toBeInTheDocument();
  });

  it("keeps the report and shows the error when confirming fails", async () => {
    api.dryRun.mockResolvedValue(report);
    api.confirm.mockRejectedValue(
      new ApiError({
        status: 404,
        code: "import_not_found",
        title: "t",
        detail: "d",
      }),
    );
    const user = userEvent.setup();
    render(<ImportUpload />);
    await user.upload(screen.getByLabelText(/Product file/), csvFile());
    await user.click(screen.getByRole("button", { name: "Check file" }));
    await user.click(
      await screen.findByRole("button", { name: "Confirm import" }),
    );
    expect(await screen.findByText(/no longer exists/)).toBeInTheDocument();
    expect(router.push).not.toHaveBeenCalled();
  });
});

const pagination = { page: 1, page_size: 20, total_items: 1, total_pages: 1 };

describe("ImportsView", () => {
  it("lists imports with status text, counts and filters", () => {
    const list: ImportList = {
      items: [job, { ...job, id: 4, retry_of: 3 }],
      pagination,
    };
    render(
      <ImportsView query={{ page: 1 }} result={{ ok: true, data: list }} />,
    );
    expect(screen.getAllByText("Partially succeeded").length).toBeGreaterThan(
      0,
    );
    expect(screen.getByText("retry of #3")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /#3/ })).toHaveAttribute(
      "href",
      "/admin/imports/3",
    );
    expect(screen.getByRole("link", { name: "Failed" })).toHaveAttribute(
      "href",
      "/admin/imports?status=failed",
    );
    expect(screen.getByRole("link", { name: "All" })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });

  it("shows empty and error states", () => {
    const { rerender } = render(
      <ImportsView
        query={{ status: "failed", page: 1 }}
        result={{
          ok: true,
          data: {
            items: [],
            pagination: { ...pagination, total_items: 0, total_pages: 0 },
          },
        }}
      />,
    );
    expect(screen.getByText("No imports found")).toBeInTheDocument();
    rerender(
      <ImportsView
        query={{ page: 1 }}
        result={{
          ok: false,
          message: "Could not load",
          correlationId: "cid-1",
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("cid-1");
  });
});

const detail: ImportDetail = {
  ...job,
  status: "failed",
  attempts: [
    {
      attempt_number: 1,
      outcome: "permanent_error",
      started_at: "2026-12-16T10:00:05Z",
      finished_at: null,
      error: "PermanentJobError: No row of the file could be imported.",
    },
  ],
  max_attempts: 5,
  last_error: "PermanentJobError: No row",
  retried_by: [5],
  can_retry: true,
};
const errors: ImportErrorList = {
  items: [
    {
      id: 1,
      row: 2,
      kind: "invalid",
      field: "price_cents",
      reason: "price_cents is required",
    },
  ],
  pagination,
};

const none: Loaded<DuplicateList> = {
  ok: true,
  data: {
    items: [],
    pending: 0,
    releasable: 0,
    pagination: { ...pagination, total_items: 0, total_pages: 0 },
  },
};

describe("ImportDetailView", () => {
  it("shows counts, attempts, errors and a retry that calls the API", async () => {
    api.retry.mockResolvedValue({ ...job, id: 6, retry_of: 3 });
    const user = userEvent.setup();
    render(
      <ImportDetailView
        job={detail}
        errors={{ ok: true, data: errors }}
        duplicates={none}
        canWrite
      />,
    );
    expect(screen.getByText("price_cents is required")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "#5" })).toHaveAttribute(
      "href",
      "/admin/imports/5",
    );
    expect(
      screen.getByRole("link", { name: "Download as CSV" }),
    ).toHaveAttribute("href", "/api/v1/admin/imports/3/errors.csv");
    await user.click(screen.getByRole("button", { name: "Retry import" }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", {
        name: "Retry import",
      }),
    );
    await waitFor(() => expect(api.retry).toHaveBeenCalledWith(3));
  });

  it("hides retry without write permission or when not retryable", () => {
    const { rerender } = render(
      <ImportDetailView
        job={detail}
        errors={{ ok: true, data: errors }}
        duplicates={none}
        canWrite={false}
      />,
    );
    expect(screen.queryByRole("button", { name: "Retry import" })).toBeNull();
    rerender(
      <ImportDetailView
        job={{ ...detail, can_retry: false }}
        errors={{ ok: true, data: errors }}
        duplicates={none}
        canWrite
      />,
    );
    expect(screen.queryByRole("button", { name: "Retry import" })).toBeNull();
  });

  it("shows an empty errors state", () => {
    render(
      <ImportDetailView
        job={{ ...detail, status: "succeeded", can_retry: false }}
        errors={{
          ok: true,
          data: {
            items: [],
            pagination: { ...pagination, total_items: 0, total_pages: 0 },
          },
        }}
        duplicates={none}
        canWrite
      />,
    );
    expect(screen.getByText("No row errors")).toBeInTheDocument();
  });
});
