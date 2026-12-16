import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { parsePeriod, periodHref } from "@/lib/admin/dashboard";
import type { Dashboard, ImportList } from "@/lib/api/models";

import { DashboardView } from "./dashboard-view";

// The charting library is lazy and browser-only; the text alternative is what is tested here.
vi.mock("./revenue-chart-loader", () => ({
  RevenueChartLoader: () => <div data-testid="chart" />,
}));

const data: Dashboard = {
  period: "30d",
  window_start: "2026-11-11T00:00:00Z",
  generated_at: "2026-12-10T15:00:00Z",
  revenue_cents: 150_050,
  order_count: 3,
  average_order_value_cents: 50_016,
  excluded_orders: {
    pending_payment: 1,
    payment_failed: 2,
    cancelled: 4,
    refunded: 5,
  },
  daily: [
    { date: "2026-12-09", revenue_cents: 50_050, order_count: 1 },
    { date: "2026-12-10", revenue_cents: 100_000, order_count: 2 },
  ],
  inventory: {
    low_stock_count: 2,
    out_of_stock_count: 1,
    urgent: [
      {
        product_id: 7,
        sku: "SKU-7",
        name: "<b>Phone</b>",
        availability: "out_of_stock",
        on_hand: 0,
        low_stock_threshold: 5,
      },
    ],
  },
  imports: { status: "not_available", available_from: "M5" },
};

const importList: ImportList = {
  items: [
    {
      id: 9,
      job_id: 4,
      status: "partially_succeeded",
      source: "upload",
      filename: "<b>feed</b>.csv",
      sha256: "a".repeat(64),
      requested_by: 1,
      total_rows: 15,
      counts: { created: 10, updated: 2, skipped: 0, failed: 3 },
      retry_of: null,
      created_at: "2026-12-10T10:00:00Z",
      started_at: "2026-12-10T10:00:01Z",
      finished_at: "2026-12-10T10:00:09Z",
    },
  ],
  pagination: { page: 1, page_size: 5, total_items: 1, total_pages: 1 },
};

const empty: Dashboard = {
  ...data,
  revenue_cents: 0,
  order_count: 0,
  average_order_value_cents: 0,
  daily: [{ date: "2026-12-10", revenue_cents: 0, order_count: 0 }],
  inventory: { ...data.inventory, urgent: [] },
};

describe("DashboardView", () => {
  it("renders the KPIs from integer cents", () => {
    render(<DashboardView period="30d" result={{ ok: true, data }} />);
    const kpi = (label: string) =>
      screen.getByText(label, { selector: "dt" }).closest("div")!;
    expect(
      within(kpi("Simulated revenue")).getByText("$1,500.50"),
    ).toBeInTheDocument();
    expect(within(kpi("Orders")).getByText("3")).toBeInTheDocument();
    expect(
      within(kpi("Orders")).getByText(/12 not counted: 1 pending, 2 declined/),
    ).toBeInTheDocument();
    expect(
      within(kpi("Average order value")).getByText("$500.16"),
    ).toBeInTheDocument();
    expect(
      within(kpi("Low-stock products")).getByText("2"),
    ).toBeInTheDocument();
  });

  it("keeps the KPI list valid: only dt and dd inside each group (axe definition-list)", () => {
    const { container } = render(
      <DashboardView period="30d" result={{ ok: true, data }} />,
    );
    const list = container.querySelector("dl")!;
    for (const group of Array.from(list.children)) {
      expect(group.tagName).toBe("DIV");
      for (const child of Array.from(group.children)) {
        expect(["DT", "DD"]).toContain(child.tagName);
      }
    }
  });

  it("lists urgent products as text and links to inventory", () => {
    render(<DashboardView period="30d" result={{ ok: true, data }} />);
    expect(screen.getByText("<b>Phone</b>")).toBeInTheDocument();
    expect(screen.getByText("Out of stock")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open inventory" }),
    ).toHaveAttribute("href", "/admin/inventory");
  });

  it("hides the imports card without imports.read", () => {
    render(<DashboardView period="30d" result={{ ok: true, data }} />);
    expect(
      screen.queryByRole("region", { name: "Recent imports" }),
    ).not.toBeInTheDocument();
  });

  it("lists recent imports with status, counts and links", () => {
    render(
      <DashboardView
        period="30d"
        result={{ ok: true, data }}
        imports={{ ok: true, data: importList }}
      />,
    );
    const card = screen.getByRole("region", { name: "Recent imports" });
    expect(within(card).getByText("Partially succeeded")).toBeInTheDocument();
    expect(
      within(card).getByText(/10 created, 2 updated, 3 failed/),
    ).toBeVisible();
    expect(
      within(card).getByRole("link", { name: /<b>feed<\/b>\.csv/ }),
    ).toHaveAttribute("href", "/admin/imports/9");
    expect(
      within(card).getByRole("link", { name: "All imports" }),
    ).toHaveAttribute("href", "/admin/imports");
    expect(within(card).getByText("<b>feed</b>.csv")).toBeInTheDocument();
  });

  it("shows the empty imports state", () => {
    render(
      <DashboardView
        period="30d"
        result={{ ok: true, data }}
        imports={{
          ok: true,
          data: {
            items: [],
            pagination: { ...importList.pagination, total_items: 0 },
          },
        }}
      />,
    );
    expect(screen.getByText("No imports yet.")).toBeInTheDocument();
  });

  it("shows a safe imports error without hiding the rest of the dashboard", () => {
    render(
      <DashboardView
        period="30d"
        result={{ ok: true, data }}
        imports={{ ok: false, message: "Try later.", correlationId: "c-1" }}
      />,
    );
    const card = screen.getByRole("region", { name: "Recent imports" });
    expect(within(card).getByRole("alert")).toHaveTextContent("Try later.");
    expect(within(card).getByText("c-1")).toBeInTheDocument();
    expect(screen.getByText("Needs restocking")).toBeInTheDocument();
  });

  it("gives the chart a text alternative", () => {
    render(<DashboardView period="30d" result={{ ok: true, data }} />);
    expect(screen.getByTestId("chart")).toBeInTheDocument();
    expect(
      screen.getByText(/Highest day: 2026-12-10, \$1,000\.00/),
    ).toBeVisible();
    const table = screen.getByRole("table", {
      name: "Revenue and orders per UTC day",
    });
    const row = within(table).getByRole("row", { name: /2026-12-09/ });
    expect(within(row).getByText("$500.50")).toBeInTheDocument();
  });

  it("shows the empty state and no chart without orders", () => {
    render(<DashboardView period="7d" result={{ ok: true, data: empty }} />);
    expect(
      screen.getAllByText(/No orders in this period/).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
    expect(
      screen.getByText("No active products are low or out of stock."),
    ).toBeInTheDocument();
  });

  it("shows a safe error with the reference", () => {
    render(
      <DashboardView
        period="30d"
        result={{
          ok: false,
          message: "Try again later.",
          correlationId: "corr-9",
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Try again later.");
    expect(screen.getByText("corr-9")).toBeInTheDocument();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });
});

describe("period selector", () => {
  it("links each period into the URL and marks the current one", () => {
    render(<DashboardView period="90d" result={{ ok: true, data }} />);
    const nav = screen.getByRole("navigation", { name: "Reporting period" });
    const href = (name: string) =>
      within(nav).getByRole("link", { name }).getAttribute("href");
    expect(href("7 days")).toBe("/admin?period=7d");
    expect(href("30 days")).toBe("/admin");
    expect(href("All time")).toBe("/admin?period=all");
    expect(within(nav).getByRole("link", { name: "90 days" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("accepts only allow-listed periods from the URL", () => {
    expect(parsePeriod("7d")).toBe("7d");
    expect(parsePeriod(["all", "7d"])).toBe("all");
    expect(parsePeriod("1y")).toBe("30d");
    expect(parsePeriod(undefined)).toBe("30d");
    expect(periodHref("30d")).toBe("/admin");
  });
});
