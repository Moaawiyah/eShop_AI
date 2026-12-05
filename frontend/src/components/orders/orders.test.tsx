import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { OrderList } from "@/lib/api/models";
import { order, orderDetail } from "@/lib/commerce/test-fixtures";

import { OrderConfirmation } from "./order-confirmation";
import { OrderDetailView } from "./order-detail-view";
import { OrderListView } from "./order-list";

const router = { refresh: vi.fn() };
const api = vi.hoisted(() => ({ cancel: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/commerce/api", () => ({ ordersApi: api }));

const NOTICE = /Payments are simulated\. No real payment is taken/;

beforeEach(() => {
  vi.clearAllMocks();
});

function list(overrides: Partial<OrderList> = {}): OrderList {
  return {
    items: [
      {
        order_number: "ORD-1",
        status: "paid",
        created_at: "2026-12-01T10:00:00Z",
        total_cents: 299_998,
        item_count: 2,
        tracking_number: null,
      },
      {
        order_number: "ORD-2",
        status: "cancelled",
        created_at: "2026-11-20T10:00:00Z",
        total_cents: 1_999,
        item_count: 1,
        tracking_number: null,
      },
    ],
    pagination: { page: 2, page_size: 2, total_items: 5, total_pages: 3 },
    ...overrides,
  };
}

describe("OrderListView", () => {
  it("lists orders with status text, totals, dates and links", () => {
    render(<OrderListView orders={list()} />);
    expect(screen.getByRole("link", { name: "ORD-1" })).toHaveAttribute(
      "href",
      "/account/orders/ORD-1",
    );
    expect(screen.getByText("Paid")).toBeInTheDocument();
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
    expect(screen.getByText("$2,999.98")).toBeInTheDocument();
    expect(screen.getByText(/Dec 1, 2026/)).toBeInTheDocument();
  });

  it("paginates with previous and next links", () => {
    render(<OrderListView orders={list()} />);
    const nav = screen.getByRole("navigation", { name: "Order list pages" });
    expect(nav).toHaveTextContent("Page 2 of 3");
    expect(screen.getByRole("link", { name: "Previous" })).toHaveAttribute(
      "href",
      "/account/orders?page=1",
    );
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute(
      "href",
      "/account/orders?page=3",
    );
  });

  it("has an empty state", () => {
    render(
      <OrderListView
        orders={list({
          items: [],
          pagination: {
            page: 1,
            page_size: 10,
            total_items: 0,
            total_pages: 0,
          },
        })}
      />,
    );
    expect(screen.getByText("No orders yet")).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Order list pages" }),
    ).toBeNull();
  });
});

describe("OrderDetailView", () => {
  it("shows items, totals, address, tracking and the simulated notice", () => {
    render(<OrderDetailView order={orderDetail()} />);
    expect(
      screen.getByRole("heading", { level: 1, name: /ORD-20261201-ABC123/ }),
    ).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent(NOTICE);
    expect(
      screen.getByRole("table", { name: "Items in this order" }),
    ).toBeVisible();
    expect(screen.getByText("1 Analytical Way")).toBeInTheDocument();
    expect(
      screen.getByText("Standard shipping", { exact: false }),
    ).toBeVisible();
    expect(screen.getByText("SIM-TRACK-1")).toBeVisible();
  });

  it("labels projected steps as estimated and simulated, not occurred", () => {
    render(<OrderDetailView order={orderDetail()} />);
    const items = screen
      .getAllByRole("listitem")
      .filter((li) => /Payment approved|Shipped/.test(li.textContent ?? ""));
    expect(items).toHaveLength(2);
    expect(items[0]).not.toHaveTextContent("simulated tracking");
    expect(items[0]).toHaveTextContent("(completed)");
    expect(items[1]).toHaveTextContent("Estimated — simulated tracking");
    expect(items[1]).toHaveTextContent("(upcoming)");
    expect(items[1]).toHaveTextContent(/Estimated Dec 2, 2026/);
  });

  it("hides cancel when the order is not cancellable", () => {
    render(<OrderDetailView order={orderDetail({ cancellable: false })} />);
    expect(screen.queryByRole("button", { name: /Cancel order/ })).toBeNull();
  });

  it("cancels after an inline confirmation (no window.confirm)", async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, "confirm");
    api.cancel.mockResolvedValue(orderDetail({ status: "cancelled" }));
    render(<OrderDetailView order={orderDetail()} />);
    await user.click(screen.getByRole("button", { name: /Cancel order/ }));
    expect(api.cancel).not.toHaveBeenCalled();
    const group = screen.getByRole("group", { name: /Cancel order ORD-/ });
    expect(group).toBeVisible();
    expect(screen.getByText(/This cannot be undone/)).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Yes, cancel order" }));
    expect(api.cancel).toHaveBeenCalledWith("ORD-20261201-ABC123");
    expect(await screen.findByText("Your order was cancelled.")).toBeVisible();
    expect(router.refresh).toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
  });

  it("keeps the order when the customer chooses to keep it", async () => {
    const user = userEvent.setup();
    render(<OrderDetailView order={orderDetail()} />);
    await user.click(screen.getByRole("button", { name: /Cancel order/ }));
    await user.click(screen.getByRole("button", { name: "Keep order" }));
    expect(api.cancel).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: /Cancel order/ }),
      ).toHaveFocus(),
    );
  });

  it("explains an invalid transition and refreshes", async () => {
    const user = userEvent.setup();
    api.cancel.mockRejectedValue(
      new ApiError({
        status: 409,
        code: "invalid_transition",
        title: "t",
        detail: "d",
      }),
    );
    render(<OrderDetailView order={orderDetail()} />);
    await user.click(screen.getByRole("button", { name: /Cancel order/ }));
    await user.click(screen.getByRole("button", { name: "Yes, cancel order" }));
    expect(
      await screen.findByText("This order can no longer be cancelled."),
    ).toBeVisible();
    expect(router.refresh).toHaveBeenCalled();
  });
});

describe("OrderConfirmation", () => {
  it("shows the number, items, totals, tracking and the simulated notice", () => {
    render(<OrderConfirmation order={orderDetail()} />);
    expect(screen.getByText("ORD-20261201-ABC123")).toBeVisible();
    expect(screen.getByText("SIM-TRACK-1")).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent(NOTICE);
    expect(screen.getByText("Vexel Strider 15")).toBeVisible();
    expect(screen.getAllByText("$2,999.98").length).toBeGreaterThan(0);
    expect(
      screen.getByRole("link", { name: "View order and tracking" }),
    ).toHaveAttribute("href", "/account/orders/ORD-20261201-ABC123");
  });

  it("omits the tracking line without a number", () => {
    render(
      <OrderConfirmation
        order={orderDetail({ ...order(), tracking_number: null })}
      />,
    );
    expect(screen.queryByText(/tracking number/i)).toBeNull();
  });
});
