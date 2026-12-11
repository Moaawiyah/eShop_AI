import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  analyticsHref,
  parseAnalyticsQuery,
  toAnalyticsApiQuery,
  type AnalyticsQuery,
} from "@/lib/admin/analytics-query";
import type { Analytics } from "@/lib/api/models";

import { AnalyticsView } from "./analytics-view";
import { formatChange } from "./format";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
// The charting library is lazy and browser-only; the text alternative is what is tested here.
vi.mock("./trend-chart-loader", () => ({
  TrendChartLoader: () => <div data-testid="chart" />,
}));

const data: Analytics = {
  window: { preset: "7d", start: "2026-12-04", end: "2026-12-10", days: 7 },
  granularity: "day",
  generated_at: "2026-12-10T15:00:00Z",
  revenue_cents: 150_050,
  order_count: 3,
  trend: [
    { bucket_start: "2026-12-09", revenue_cents: 50_050, order_count: 1 },
    { bucket_start: "2026-12-10", revenue_cents: 100_000, order_count: 2 },
  ],
  comparison: {
    start: "2026-11-27",
    end: "2026-12-03",
    revenue_cents: 100_000,
    order_count: 0,
    revenue_change_pct: 50.1,
    order_count_change_pct: null,
  },
  top_products: {
    by_revenue: [
      {
        product_id: 7,
        sku: "SKU-7",
        name: "<b>Phone</b>",
        units: 2,
        revenue_cents: 120_000,
      },
    ],
    by_units: [
      {
        product_id: 8,
        sku: "SKU-8",
        name: "Cable",
        units: 9,
        revenue_cents: 9_000,
      },
    ],
  },
  categories: [
    {
      category_id: 1,
      name: "Computers",
      revenue_cents: 150_050,
      units: 5,
      order_count: 3,
    },
  ],
};
const preset: AnalyticsQuery = { kind: "preset", period: "7d", compare: true };

beforeEach(() => push.mockClear());

describe("AnalyticsView", () => {
  it("shows the trend as text, the comparison and the tables", () => {
    render(<AnalyticsView query={preset} result={{ ok: true, data }} />);
    expect(screen.getByTestId("chart")).toBeInTheDocument();
    expect(screen.getByText(/\$1,500\.50 from 3 orders/)).toBeInTheDocument();
    expect(
      screen.getByText(/Revenue \+50\.1%, orders n\/a/),
    ).toBeInTheDocument();
    const text = screen.getByRole("table", { name: /per UTC day/ });
    expect(within(text).getByText("$1,000.00")).toBeInTheDocument();
    const byRevenue = screen.getByRole("region", {
      name: "Top products by revenue",
    });
    expect(within(byRevenue).getByText("<b>Phone</b>")).toBeInTheDocument();
    expect(within(byRevenue).getByText("$1,200.00")).toBeInTheDocument();
    expect(
      within(
        screen.getByRole("region", { name: "Top products by units" }),
      ).getByText("Cable"),
    ).toBeInTheDocument();
    expect(
      within(
        screen.getByRole("region", { name: "Category performance" }),
      ).getByText("Computers"),
    ).toBeInTheDocument();
  });

  it("labels weekly buckets", () => {
    render(
      <AnalyticsView
        query={preset}
        result={{
          ok: true,
          data: { ...data, granularity: "week", comparison: null },
        }}
      />,
    );
    expect(
      screen.getByRole("heading", { name: "Revenue by week" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Previous period/)).not.toBeInTheDocument();
  });

  it("shows the empty state", () => {
    render(
      <AnalyticsView
        query={preset}
        result={{
          ok: true,
          data: { ...data, order_count: 0, revenue_cents: 0 },
        }}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "No sales in this range",
    );
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });

  it("shows the error state with the correlation id", () => {
    render(
      <AnalyticsView
        query={preset}
        result={{ ok: false, message: "Try again.", correlationId: "abc-123" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("abc-123");
  });

  it("marks the current preset and keeps the comparison in the links", () => {
    render(<AnalyticsView query={preset} result={{ ok: true, data }} />);
    const nav = screen.getByRole("navigation", { name: "Reporting range" });
    expect(within(nav).getByRole("link", { name: "7 days" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "90 days" })).toHaveAttribute(
      "href",
      "/admin/analytics?period=90d&compare=1",
    );
    // Comparison is on: the toggle link says so in its text (aria-pressed is invalid on links).
    const toggle = within(nav).getByRole("link", { name: "Hide comparison" });
    expect(toggle).toHaveAttribute("href", "/admin/analytics?period=7d");
    expect(toggle).not.toHaveAttribute("aria-pressed");
  });

  it("submits a custom range to the URL", () => {
    render(<AnalyticsView query={preset} result={{ ok: true, data }} />);
    fireEvent.change(screen.getByLabelText("From (UTC)"), {
      target: { value: "2026-11-01" },
    });
    fireEvent.change(screen.getByLabelText("To (UTC)"), {
      target: { value: "2026-11-30" },
    });
    fireEvent.submit(
      screen.getByRole("form", { name: "Custom date range (UTC)" }),
    );
    expect(push).toHaveBeenCalledWith(
      "/admin/analytics?compare=1&from=2026-11-01&to=2026-11-30",
    );
  });
});

describe("analytics query", () => {
  it("parses presets and custom ranges, dropping invalid values", () => {
    expect(parseAnalyticsQuery({})).toEqual({
      kind: "preset",
      period: "30d",
      compare: false,
    });
    expect(parseAnalyticsQuery({ period: ["365d"], compare: "1" })).toEqual({
      kind: "preset",
      period: "365d",
      compare: true,
    });
    expect(parseAnalyticsQuery({ period: "2y" })).toMatchObject({
      period: "30d",
    });
    expect(
      parseAnalyticsQuery({ from: "2026-11-01", to: "2026-11-30" }),
    ).toEqual({
      kind: "custom",
      from: "2026-11-01",
      to: "2026-11-30",
      compare: false,
    });
    expect(
      parseAnalyticsQuery({ from: "2026-13-45", to: "2026-11-30" }),
    ).toMatchObject({
      kind: "preset",
    });
    expect(parseAnalyticsQuery({ from: "2026-11-01" })).toMatchObject({
      kind: "preset",
    });
  });

  it("builds URLs and API queries", () => {
    expect(
      analyticsHref({ kind: "preset", period: "30d", compare: false }),
    ).toBe("/admin/analytics");
    expect(
      analyticsHref({
        kind: "custom",
        from: "2026-11-01",
        to: "2026-11-30",
        compare: true,
      }),
    ).toBe("/admin/analytics?from=2026-11-01&to=2026-11-30&compare=1");
    expect(toAnalyticsApiQuery(preset)).toEqual({
      period: "7d",
      compare: true,
    });
    expect(
      toAnalyticsApiQuery({
        kind: "custom",
        from: "2026-11-01",
        to: "2026-11-30",
        compare: false,
      }),
    ).toEqual({ from: "2026-11-01", to: "2026-11-30" });
  });

  it("formats changes, with n/a for an undefined one", () => {
    expect(formatChange(null)).toBe("n/a");
    expect(formatChange(12.5)).toBe("+12.5%");
    expect(formatChange(-4.5)).toBe("-4.5%");
    expect(formatChange(0)).toBe("0.0%");
  });
});
