import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type {
  PriceApproval,
  PriceApprovalList,
  PriceSyncRuns,
} from "@/lib/api/models";
import { parsePriceSyncQuery } from "@/lib/admin/price-sync-query";

import { HeldChanges } from "./held-changes";
import { RunNowAction } from "./run-actions";
import { RunsSummary } from "./runs-summary";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  runNow: vi.fn(),
  approve: vi.fn(),
  reject: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ priceSyncApi: api }));

beforeEach(() => vi.clearAllMocks());

const row: PriceApproval = {
  id: 4,
  run_id: 1,
  product_id: 9,
  product_sku: "SKU-9",
  product_name: "Mock Laptop",
  old_cents: 10_000,
  proposed_cents: 15_000,
  change_pct: 50,
  source: "simulator",
  simulated: true,
  status: "pending",
  decided_by: null,
  decided_at: null,
  created_at: "2026-12-16T12:00:00Z",
};

function list(items: PriceApproval[]): PriceApprovalList {
  return {
    items,
    pagination: {
      page: 1,
      page_size: 20,
      total_items: items.length,
      total_pages: 1,
    },
  };
}

const query = { status: "pending", page: 1 } as const;

describe("held changes", () => {
  it("shows the change, the simulated label and a history link", () => {
    render(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([row]) }}
        canWrite
      />,
    );
    expect(screen.getByText("$100.00")).toBeInTheDocument();
    expect(screen.getByText("$150.00")).toBeInTheDocument();
    expect(screen.getByText("+50.00%")).toBeInTheDocument();
    expect(screen.getByText("Simulated")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Price history of Mock Laptop/ }),
    ).toHaveAttribute("href", "/admin/price-history?product_id=9");
  });

  it("asks for confirmation, then approves once and refreshes", async () => {
    api.approve.mockResolvedValue(row);
    render(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([row]) }}
        canWrite
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Approve/ }));
    expect(api.approve).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/becomes \$150.00/)).toBeInTheDocument();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Approve change" }),
    );
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(4));
    expect(api.approve).toHaveBeenCalledTimes(1);
    expect(router.refresh).toHaveBeenCalled();
  });

  it("rejects after confirmation", async () => {
    api.reject.mockResolvedValue(row);
    render(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([row]) }}
        canWrite
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Reject/ }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Reject change" }),
    );
    await waitFor(() => expect(api.reject).toHaveBeenCalledWith(4));
  });

  it("shows a stale price error and offers a reload", async () => {
    api.approve.mockRejectedValue(
      new ApiError({
        status: 409,
        code: "price_changed",
        title: "Conflict",
        detail: "The price changed.",
        correlationId: "cid-1",
      }),
    );
    render(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([row]) }}
        canWrite
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Approve/ }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Approve change" }),
    );
    expect(
      await within(dialog).findByRole("button", { name: "Reload" }),
    ).toBeInTheDocument();
  });

  it("hides the decision buttons without write permission and for decided rows", () => {
    const { rerender } = render(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([row]) }}
        canWrite={false}
      />,
    );
    expect(
      screen.queryByRole("button", { name: /Approve/ }),
    ).not.toBeInTheDocument();
    rerender(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([{ ...row, status: "approved" }]) }}
        canWrite
      />,
    );
    expect(
      screen.queryByRole("button", { name: /Approve/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Approved", { selector: "span" }),
    ).toBeInTheDocument();
  });

  it("has empty and error states", () => {
    const { rerender } = render(
      <HeldChanges
        query={query}
        result={{ ok: true, data: list([]) }}
        canWrite
      />,
    );
    expect(screen.getByText("No price changes found")).toBeInTheDocument();
    rerender(
      <HeldChanges
        query={query}
        result={{ ok: false, message: "Failed.", correlationId: "cid-2" }}
        canWrite
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("cid-2");
  });
});

const runs: PriceSyncRuns = {
  items: [
    {
      id: 2,
      slot_start: "2026-12-16T12:00:00Z",
      trigger: "manual",
      source: "simulator",
      simulated: true,
      threshold_percent: 30,
      examined: 12,
      applied: 9,
      held: 2,
      unchanged: 1,
      created_at: "2026-12-16T12:00:05Z",
    },
  ],
  pending_approvals: 2,
  threshold_percent: 30,
  schedule_enabled: false,
};

describe("runs summary", () => {
  it("labels prices as simulated and shows the counts", () => {
    render(<RunsSummary result={{ ok: true, data: runs }} />);
    expect(screen.getByText("Simulated prices")).toBeInTheDocument();
    expect(screen.getByText(/Changes above 30% are held/)).toBeInTheDocument();
    expect(screen.getByText(/The schedule is off/)).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
  });

  it("has empty and error states", () => {
    const { rerender } = render(
      <RunsSummary result={{ ok: true, data: { ...runs, items: [] } }} />,
    );
    expect(screen.getByText("No sync has run yet")).toBeInTheDocument();
    rerender(
      <RunsSummary
        result={{ ok: false, message: "Down.", correlationId: null }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Down.");
  });
});

describe("run now", () => {
  it("confirms before requesting a run", async () => {
    api.runNow.mockResolvedValue({
      job_id: 1,
      slot_start: "x",
      already_requested: false,
    });
    render(<RunNowAction />);
    await userEvent.click(screen.getByRole("button", { name: "Run sync now" }));
    expect(api.runNow).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Run sync" }),
    );
    await waitFor(() => expect(api.runNow).toHaveBeenCalledTimes(1));
  });
});

describe("query parsing", () => {
  it("defaults to held changes and drops invalid values", () => {
    expect(parsePriceSyncQuery({})).toEqual({ status: "pending", page: 1 });
    expect(parsePriceSyncQuery({ status: "bogus", page: "x" })).toEqual({
      status: "pending",
      page: 1,
    });
    expect(parsePriceSyncQuery({ status: "all", page: "3" })).toEqual({
      status: undefined,
      page: 3,
    });
    expect(parsePriceSyncQuery({ status: "approved" }).status).toBe("approved");
  });
});
