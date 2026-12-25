import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type {
  AdminOrderDetail,
  AdminOrderList,
  AdminOrderSummary,
} from "@/lib/api/models";

import { AdminOrderDetailView } from "./admin-order-detail";
import { OrdersView } from "./orders-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({ transition: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ ordersApi: api }));

beforeEach(() => vi.clearAllMocks());

const summary: AdminOrderSummary = {
  order_number: "ES-ABC123",
  status: "paid",
  created_at: "2026-12-01T10:00:00Z",
  total_cents: 12345,
  item_count: 2,
  tracking_number: null,
  customer: {
    id: 5,
    masked_email: "a***@example.test",
    masked_name: "A*** <b>L***",
  },
};
const pagination = { page: 1, page_size: 20, total_items: 1, total_pages: 2 };

function list(items: AdminOrderSummary[]): AdminOrderList {
  return { items, pagination };
}

const order: AdminOrderDetail = {
  order_number: "ES-ABC123",
  status: "paid",
  created_at: "2026-12-01T10:00:00Z",
  customer: { id: 5, email: "ada@example.test", display_name: "Ada <b>L</b>" },
  items: [
    {
      sku: "CAB-1",
      product_name: "Cable",
      quantity: 2,
      unit_price_cents: 1000,
      line_total_cents: 2000,
    },
  ] as AdminOrderDetail["items"],
  subtotal_cents: 2000,
  shipping_cents: 500,
  total_cents: 2500,
  shipping_method: "standard",
  shipping_address: {
    full_name: "Ada L",
    line1: "1 Main St",
    city: "Austin",
    postal_code: "73301",
    country_code: "US",
  } as AdminOrderDetail["shipping_address"],
  tracking_number: "TRK-1",
  payments: [
    {
      outcome: "approved",
      amount_cents: 2500,
      reference: "SIM-9",
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
  timeline: [
    {
      code: "paid",
      label: "Paid",
      at: "2026-12-01T10:00:00Z",
      occurred: true,
      simulated: false,
    },
  ],
  allowed_transitions: ["processing", "cancelled"],
};

function problem(status: number, code: string) {
  return new ApiError({ status, code, title: "t", detail: "d" });
}

describe("OrdersView", () => {
  it("lists orders with money from cents and names as text", () => {
    render(
      <OrdersView
        query={{ page: 1 }}
        result={{ ok: true, data: list([summary]) }}
      />,
    );
    expect(screen.getByText("$123.45")).toBeInTheDocument();
    expect(screen.getByText("A*** <b>L***")).toBeInTheDocument();
    expect(screen.getByText("a***@example.test")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
    expect(screen.getByRole("link", { name: "ES-ABC123" })).toHaveAttribute(
      "href",
      "/admin/orders/ES-ABC123",
    );
    expect(
      screen.getByRole("region", { name: "Orders, newest first" }),
    ).toHaveAttribute("tabindex", "0");
  });

  it("round-trips filters: quick paid link, pagination and submit", async () => {
    render(
      <OrdersView
        query={{ q: "ES-A", status: "paid", from: "2026-12-01", page: 1 }}
        result={{ ok: true, data: list([summary]) }}
      />,
    );
    expect(screen.getByRole("link", { name: "Paid" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByRole("link", { name: "All orders" })).toHaveAttribute(
      "href",
      "/admin/orders?q=ES-A&from=2026-12-01",
    );
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute(
      "href",
      "/admin/orders?q=ES-A&status=paid&from=2026-12-01&page=2",
    );
    const form = screen.getByRole("form", { name: "Order filters" });
    expect(within(form).getByLabelText(/Order number/)).toHaveValue("ES-A");
    expect(within(form).getByLabelText("Status")).toHaveValue("paid");
    await userEvent.selectOptions(
      within(form).getByLabelText("Status"),
      "shipped",
    );
    await userEvent.click(
      within(form).getByRole("button", { name: "Apply filters" }),
    );
    expect(router.push).toHaveBeenCalledWith(
      "/admin/orders?q=ES-A&status=shipped&from=2026-12-01",
    );
  });

  it("shows empty and error states", () => {
    const { rerender } = render(
      <OrdersView query={{ page: 1 }} result={{ ok: true, data: list([]) }} />,
    );
    expect(screen.getByText("No orders found")).toBeInTheDocument();
    rerender(
      <OrdersView
        query={{ page: 1 }}
        result={{ ok: false, message: "Could not reach", correlationId: "c-1" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Could not reach");
  });
});

describe("AdminOrderDetailView", () => {
  it("shows items, totals, address, payments, timeline and tracking", () => {
    render(<AdminOrderDetailView order={order} canWrite />);
    expect(screen.getByText("Cable")).toBeInTheDocument();
    expect(screen.getByText("$25.00", { selector: "dd" })).toBeInTheDocument();
    expect(screen.getByText("1 Main St")).toBeInTheDocument();
    expect(screen.getByText("SIM-9")).toBeInTheDocument();
    expect(screen.getByText("TRK-1")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/simulated/i);
  });

  it("offers only the allowed transitions", () => {
    render(<AdminOrderDetailView order={order} canWrite />);
    const group = screen.getByRole("group", { name: "Order actions" });
    expect(within(group).getAllByRole("button")).toHaveLength(2);
    expect(
      within(group).getByRole("button", { name: "Mark as processing" }),
    ).toBeInTheDocument();
    expect(
      within(group).getByRole("button", { name: "Cancel order" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Mark as shipped" }),
    ).toBeNull();
  });

  it("offers nothing when there are no transitions or no permission", () => {
    const { rerender } = render(
      <AdminOrderDetailView
        order={{ ...order, allowed_transitions: [] }}
        canWrite
      />,
    );
    expect(screen.getByText(/No status changes/)).toBeInTheDocument();
    rerender(<AdminOrderDetailView order={order} canWrite={false} />);
    expect(screen.queryByRole("group", { name: "Order actions" })).toBeNull();
  });

  it("confirms, sends the note and refreshes", async () => {
    api.transition.mockResolvedValue({});
    render(<AdminOrderDetailView order={order} canWrite />);
    await userEvent.click(
      screen.getByRole("button", { name: "Mark as processing" }),
    );
    const dialog = screen.getByRole("alertdialog");
    expect(api.transition).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText(/Note/), "packing now");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Mark as processing" }),
    );
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(api.transition).toHaveBeenCalledWith(
      "ES-ABC123",
      "processing",
      "packing now",
    );
  });

  it("cancelling the dialog sends nothing", async () => {
    render(<AdminOrderDetailView order={order} canWrite />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    await userEvent.click(screen.getByRole("button", { name: "Keep as is" }));
    expect(api.transition).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("offers a reload after invalid_transition", async () => {
    api.transition.mockRejectedValue(problem(409, "invalid_transition"));
    render(<AdminOrderDetailView order={order} canWrite />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    const dialog = screen.getByRole("alertdialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Cancel order" }),
    );
    expect(await within(dialog).findByText(/has changed/)).toBeInTheDocument();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Reload" }),
    );
    expect(router.refresh).toHaveBeenCalled();
  });
});
