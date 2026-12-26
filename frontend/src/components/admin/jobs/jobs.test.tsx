import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type {
  Job,
  JobDetail,
  JobList,
  PriceHistoryList,
} from "@/lib/api/models";

import { PriceHistoryView } from "../price-history/price-history-view";
import { JobDetailView } from "./job-detail";
import { DeadLetterView, JobsView } from "./jobs-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({ retry: vi.fn(), discard: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ jobsApi: api }));

beforeEach(() => vi.clearAllMocks());

const job: Job = {
  id: 9,
  job_type: "import_products",
  status: "failed",
  attempts: 1,
  max_attempts: 5,
  run_at: "2026-12-16T10:00:00Z",
  created_at: "2026-12-16T10:00:00Z",
  started_at: "2026-12-16T10:00:05Z",
  finished_at: "2026-12-16T10:00:09Z",
  dead_lettered_at: "2026-12-16T10:00:09Z",
  discarded_at: null,
  retry_of: null,
  last_error: "PermanentJobError: <b>No row</b> could be imported",
  in_dead_letter_queue: true,
};
const pagination = { page: 1, page_size: 20, total_items: 1, total_pages: 1 };
const list = (items: Job[]): JobList => ({
  items,
  pagination: { ...pagination, total_items: items.length },
});

describe("JobsView", () => {
  it("lists jobs with status, queue note, retry link and escaped errors", () => {
    render(
      <JobsView
        query={{ page: 1 }}
        result={{
          ok: true,
          data: list([
            job,
            {
              ...job,
              id: 10,
              retry_of: 9,
              status: "queued",
              in_dead_letter_queue: false,
              last_error: null,
            },
          ]),
        }}
      />,
    );
    const table = screen.getByRole("table", {
      name: "Background jobs, newest first",
    });
    expect(within(table).getByRole("link", { name: /^#9/ })).toHaveAttribute(
      "href",
      "/admin/jobs/9",
    );
    expect(within(table).getByText("retry of #9")).toBeInTheDocument();
    expect(within(table).getByText("In dead-letter queue")).toBeInTheDocument();
    expect(table.querySelector("b")).toBeNull(); // plain text, never HTML
    expect(screen.getByText(/<b>No row<\/b>/)).toBeInTheDocument();
  });

  it("keeps the job type on one line in both lists", () => {
    const { unmount } = render(
      <JobsView query={{ page: 1 }} result={{ ok: true, data: list([job]) }} />,
    );
    expect(screen.getByTestId("job-type")).toHaveClass("whitespace-nowrap");
    expect(screen.getByTestId("job-type")).not.toHaveClass("break-all");
    unmount();
    render(<DeadLetterView result={{ ok: true, data: list([job]) }} />);
    expect(screen.getByTestId("job-type")).toHaveClass("whitespace-nowrap");
  });

  it("marks the current status filter and offers the date filters", () => {
    render(
      <JobsView
        query={{ page: 1, status: "failed" }}
        result={{ ok: true, data: list([job]) }}
      />,
    );
    expect(screen.getByRole("link", { name: "Failed" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByLabelText("From (UTC date)")).toBeInTheDocument();
    expect(screen.getByLabelText("Job type")).toBeInTheDocument();
  });

  it("shows empty and error states", () => {
    const { rerender } = render(
      <JobsView query={{ page: 1 }} result={{ ok: true, data: list([]) }} />,
    );
    expect(screen.getByText("No jobs found")).toBeInTheDocument();
    rerender(
      <JobsView
        query={{ page: 1 }}
        result={{
          ok: false,
          message: "Could not reach the server.",
          correlationId: "abc-123",
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("abc-123");
  });
});

describe("DeadLetterView", () => {
  it("lists dead-lettered jobs", () => {
    render(<DeadLetterView result={{ ok: true, data: list([job]) }} />);
    expect(
      screen.getByRole("table", { name: "Dead-letter queue, newest first" }),
    ).toBeInTheDocument();
  });

  it("shows empty and unauthorized-style error states", () => {
    const { rerender } = render(
      <DeadLetterView result={{ ok: true, data: list([]) }} />,
    );
    expect(
      screen.getByText("The dead-letter queue is empty"),
    ).toBeInTheDocument();
    rerender(
      <DeadLetterView
        result={{
          ok: false,
          message: "You do not have permission to do that.",
          correlationId: null,
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("permission");
  });
});

const detail: JobDetail = {
  ...job,
  actor_id: 1,
  correlation_id: "corr-1",
  payload: { file_id: 3, api_token: "[REDACTED]" },
  result: null,
  attempt_history: [
    {
      attempt_number: 1,
      worker_id: "w1",
      outcome: "permanent_error",
      started_at: "2026-12-16T10:00:05Z",
      finished_at: "2026-12-16T10:00:09Z",
      error: "PermanentJobError: No row could be imported.",
    },
  ],
  retried_by: [11],
  import_id: 4,
  can_retry: true,
  can_discard: true,
};

async function confirmIn(
  name: string,
  user: ReturnType<typeof userEvent.setup>,
) {
  await user.click(screen.getByRole("button", { name }));
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name,
    }),
  );
}

describe("JobDetailView", () => {
  it("shows attempts, links, redacted payload and retries after confirmation", async () => {
    api.retry.mockResolvedValue({ ...job, id: 12, retry_of: 9 });
    const user = userEvent.setup();
    render(<JobDetailView job={detail} canWrite />);
    expect(
      screen.getByRole("table", { name: "Attempts of this job" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "#11" })).toHaveAttribute(
      "href",
      "/admin/jobs/11",
    );
    expect(
      screen.getByRole("link", { name: "Open import #4" }),
    ).toHaveAttribute("href", "/admin/imports/4");
    expect(screen.getByLabelText("Job payload")).toHaveTextContent(
      "[REDACTED]",
    );
    await user.click(screen.getByRole("button", { name: "Retry job" }));
    expect(api.retry).not.toHaveBeenCalled(); // needs the confirmation
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", {
        name: "Retry job",
      }),
    );
    await waitFor(() => expect(api.retry).toHaveBeenCalledWith(9));
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
  });

  it("discards after confirmation and shows a fixed message on failure", async () => {
    api.discard.mockRejectedValue(
      new ApiError({
        status: 409,
        code: "job_not_discardable",
        title: "t",
        detail: "raw server detail",
      }),
    );
    const user = userEvent.setup();
    render(<JobDetailView job={detail} canWrite />);
    await confirmIn("Discard job", user);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /dead-letter queue/,
    );
    expect(screen.queryByText(/raw server detail/)).toBeNull();
    expect(api.discard).toHaveBeenCalledWith(9);
  });

  it("hides the actions without write permission or when not allowed", () => {
    const { rerender } = render(
      <JobDetailView job={detail} canWrite={false} />,
    );
    expect(screen.queryByRole("button", { name: "Retry job" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Discard job" })).toBeNull();
    rerender(
      <JobDetailView
        job={{
          ...detail,
          can_retry: false,
          can_discard: false,
          discarded_at: "2026-12-16T11:00:00Z",
          in_dead_letter_queue: false,
        }}
        canWrite
      />,
    );
    expect(screen.queryByRole("button", { name: "Retry job" })).toBeNull();
    expect(screen.getAllByText("Discarded").length).toBeGreaterThan(0);
  });

  it("says when a job has not run yet", () => {
    render(
      <JobDetailView
        job={{
          ...detail,
          attempt_history: [],
          last_error: null,
          status: "queued",
          in_dead_letter_queue: false,
          can_retry: false,
          can_discard: false,
          import_id: null,
          retried_by: [],
        }}
        canWrite
      />,
    );
    expect(screen.getByText("This job has not run yet.")).toBeInTheDocument();
  });
});

const prices: PriceHistoryList = {
  items: [
    {
      id: 1,
      product_id: 7,
      sku: "SKU-7",
      product_name: "Laptop <i>X</i>",
      old_price_cents: 129999,
      new_price_cents: 119900,
      source: "price-simulator",
      simulated: true,
      changed_at: "2026-12-10T10:00:00Z",
    },
    {
      id: 2,
      product_id: 7,
      sku: "SKU-7",
      product_name: "Laptop <i>X</i>",
      old_price_cents: 100000,
      new_price_cents: 129999,
      source: "file-import",
      simulated: false,
      changed_at: "2026-12-01T10:00:00Z",
    },
  ],
  pagination: { page: 1, page_size: 25, total_items: 2, total_pages: 1 },
};

describe("PriceHistoryView", () => {
  it("formats cents as USD, labels simulated prices and links per product", () => {
    render(
      <PriceHistoryView
        query={{ page: 1 }}
        result={{ ok: true, data: prices }}
      />,
    );
    const table = screen.getByRole("table", {
      name: "Price changes, newest first",
    });
    expect(within(table).getAllByText("$1,299.99").length).toBe(2);
    expect(within(table).getByText("$1,199.00")).toBeInTheDocument();
    expect(within(table).getAllByText("Simulated")).toHaveLength(1);
    expect(table.querySelector("i")).toBeNull();
    expect(
      within(table).getAllByRole("link", { name: "Only this product" })[0],
    ).toHaveAttribute("href", "/admin/price-history?product_id=7");
    expect(screen.getByRole("note")).toHaveTextContent(/not market prices/);
  });

  // 24 px targets (WCAG 2.5.8); jsdom has no layout, so admin-a11y measures them.
  it("gives both stacked product links a 24 px minimum height", () => {
    render(
      <PriceHistoryView
        query={{ page: 1 }}
        result={{ ok: true, data: prices }}
      />,
    );
    const links = [
      ...screen.getAllByRole("link", { name: "Laptop <i>X</i>" }),
      ...screen.getAllByRole("link", { name: "Only this product" }),
    ];
    for (const link of links)
      expect(link).toHaveClass("inline-block", "min-h-6");
  });

  it("offers the per-product filter, empty and error states", () => {
    const { rerender } = render(
      <PriceHistoryView
        query={{ page: 1, productId: 7 }}
        result={{
          ok: true,
          data: {
            ...prices,
            items: [],
            pagination: {
              ...prices.pagination,
              total_items: 0,
              total_pages: 0,
            },
          },
        }}
      />,
    );
    expect(screen.getByLabelText("Product ID")).toHaveValue(7);
    expect(screen.getByText("No price changes found")).toBeInTheDocument();
    rerender(
      <PriceHistoryView
        query={{ page: 1 }}
        result={{
          ok: false,
          message: "Something failed.",
          correlationId: null,
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Something failed.");
  });
});
