import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type {
  Movement,
  MovementList,
  StockItem,
  StockList,
} from "@/lib/api/models";

import { InventoryView } from "./inventory-view";
import { MovementsView } from "./movements-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({ adjust: vi.fn(), setThreshold: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ inventoryApi: api }));

beforeEach(() => vi.clearAllMocks());

const pagination = { page: 1, page_size: 20, total_items: 1, total_pages: 1 };
const low: StockItem = {
  product: { id: 7, sku: "CAB-1", name: "USB <i>Cable</i>" },
  on_hand: 4,
  low_stock_threshold: 5,
  status: "low_stock",
  last_movement_at: "2026-12-01T10:00:00Z",
};
const out: StockItem = {
  product: { id: 8, sku: "HUB-2", name: "Hub" },
  on_hand: 0,
  low_stock_threshold: 3,
  status: "out_of_stock",
  last_movement_at: null,
};

function stock(items: StockItem[], pages = 1): StockList {
  return { items, pagination: { ...pagination, total_pages: pages } };
}

function view(
  items: StockItem[] = [low, out],
  canWrite = true,
  query: { q?: string; status: "attention" | "all"; page: number } = {
    status: "attention",
    page: 1,
  },
) {
  return render(
    <InventoryView
      query={query}
      canWrite={canWrite}
      result={{ ok: true, data: stock(items, 3) }}
    />,
  );
}

function problem(status: number, code: string) {
  return new ApiError({ status, code, title: "t", detail: "d" });
}

describe("InventoryView table", () => {
  it("shows status as text, names as text, and links the history", () => {
    view();
    const table = screen.getByRole("region", { name: "Stock levels" });
    expect(within(table).getByText("Low stock")).toBeInTheDocument();
    expect(within(table).getByText("Out of stock")).toBeInTheDocument();
    expect(screen.getByText("USB <i>Cable</i>")).toBeInTheDocument();
    expect(document.querySelector("i")).toBeNull();
    expect(
      screen.getByRole("region", { name: "Stock levels" }),
    ).toHaveAttribute("tabindex", "0");
    expect(screen.getAllByRole("link", { name: /History/ })[0]).toHaveAttribute(
      "href",
      "/admin/inventory/7",
    );
  });

  it("hides write actions without inventory.write", () => {
    view([low], false);
    expect(screen.queryByRole("button", { name: /Adjust/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Threshold/ })).toBeNull();
  });

  it("marks the attention quick filter and keeps paging in the URL", () => {
    view([low], true, { q: "cab", status: "attention", page: 1 });
    expect(
      screen.getByRole("link", { name: "Needs attention" }),
    ).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("link", { name: "All products" })).toHaveAttribute(
      "href",
      "/admin/inventory?q=cab&status=all",
    );
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute(
      "href",
      "/admin/inventory?q=cab&page=2",
    );
  });

  it("pushes the filters to the URL on submit", async () => {
    view();
    const form = screen.getByRole("form", { name: "Inventory filters" });
    await userEvent.type(within(form).getByLabelText("Name or SKU"), "hub");
    await userEvent.selectOptions(
      within(form).getByLabelText("Stock status"),
      "all",
    );
    await userEvent.click(
      within(form).getByRole("button", { name: "Apply filters" }),
    );
    expect(router.push).toHaveBeenCalledWith(
      "/admin/inventory?q=hub&status=all",
    );
  });

  it("shows empty and error states", () => {
    view([]);
    expect(screen.getByText("No products match")).toBeInTheDocument();
    render(
      <InventoryView
        query={{ status: "attention", page: 1 }}
        canWrite
        result={{ ok: false, message: "Down", correlationId: "abc-1" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Down");
    expect(screen.getByText("abc-1")).toBeInTheDocument();
  });
});

describe("adjust stock dialog", () => {
  async function open() {
    view([low]);
    await userEvent.click(screen.getByRole("button", { name: /Adjust/ }));
    return screen.getByRole("alertdialog");
  }

  it("requires a reason and previews the resulting quantity", async () => {
    const dialog = await open();
    const save = within(dialog).getByRole("button", {
      name: "Save adjustment",
    });
    await userEvent.type(within(dialog).getByLabelText("Change (units)"), "6");
    expect(save).toBeDisabled();
    expect(dialog).toHaveTextContent("Choose a reason to continue.");
    expect(dialog).toHaveTextContent("Resulting quantity: 10");
    await userEvent.selectOptions(
      within(dialog).getByLabelText(/Reason/),
      "received",
    );
    expect(save).toBeEnabled();
  });

  it("explains sign-rule violations and blocks saving", async () => {
    const dialog = await open();
    await userEvent.type(within(dialog).getByLabelText("Change (units)"), "-2");
    await userEvent.selectOptions(
      within(dialog).getByLabelText(/Reason/),
      "received",
    );
    expect(dialog).toHaveTextContent("Received must be a positive number.");
    expect(
      within(dialog).getByRole("button", { name: "Save adjustment" }),
    ).toBeDisabled();
  });

  it("submits, closes and refreshes", async () => {
    api.adjust.mockResolvedValue({});
    const dialog = await open();
    await userEvent.type(within(dialog).getByLabelText("Change (units)"), "-3");
    await userEvent.selectOptions(
      within(dialog).getByLabelText(/Reason/),
      "damaged",
    );
    await userEvent.type(within(dialog).getByLabelText(/Note/), "dropped");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Save adjustment" }),
    );
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(api.adjust).toHaveBeenCalledWith(7, {
      delta: -3,
      reason: "damaged",
      note: "dropped",
    });
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("maps server errors to fixed messages and stays open", async () => {
    api.adjust.mockRejectedValue(problem(409, "stock_would_be_negative"));
    const dialog = await open();
    await userEvent.type(within(dialog).getByLabelText("Change (units)"), "1");
    await userEvent.selectOptions(
      within(dialog).getByLabelText(/Reason/),
      "correction",
    );
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Save adjustment" }),
    );
    expect(await within(dialog).findByText(/below zero/)).toBeInTheDocument();
    expect(router.refresh).not.toHaveBeenCalled();
  });
});

describe("threshold dialog", () => {
  it("validates the range and saves", async () => {
    api.setThreshold.mockResolvedValue({});
    view([low]);
    await userEvent.click(screen.getByRole("button", { name: /Threshold/ }));
    const dialog = screen.getByRole("alertdialog");
    const input = within(dialog).getByLabelText(/Threshold \(0 to/);
    const save = within(dialog).getByRole("button", { name: "Save threshold" });
    expect(save).toBeDisabled(); // unchanged
    await userEvent.clear(input);
    await userEvent.type(input, "20000");
    expect(save).toBeDisabled();
    expect(dialog).toHaveTextContent("Enter a whole number from 0 to 10,000.");
    await userEvent.clear(input);
    await userEvent.type(input, "9");
    await userEvent.click(save);
    await waitFor(() => expect(api.setThreshold).toHaveBeenCalledWith(7, 9));
  });
});

describe("MovementsView", () => {
  const movement: Movement = {
    id: 1,
    product: { id: 7, sku: "CAB-1", name: "Cable" },
    delta: -2,
    reason: "adjustment",
    adjustment_reason: "damaged",
    note: "<script>x</script>",
    actor: { id: 1, email: "a@example.test", display_name: "Ada" },
    order_id: null,
    created_at: "2026-12-01T10:00:00Z",
  };
  const list: MovementList = { items: [movement], pagination };

  it("lists movements with the note as text and a product filter when global", () => {
    render(
      <MovementsView
        query={{ page: 1 }}
        result={{ ok: true, data: list }}
        basePath="/admin/inventory/movements"
        perProduct={false}
      />,
    );
    expect(screen.getByText("<script>x</script>")).toBeInTheDocument();
    expect(
      within(screen.getByRole("table")).getByText("Damaged"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Product ID")).toBeInTheDocument();
  });

  it("omits the product filter and column per product, and pushes filters", async () => {
    render(
      <MovementsView
        query={{ page: 1 }}
        result={{ ok: true, data: list }}
        basePath="/admin/inventory/7"
        perProduct
      />,
    );
    expect(screen.queryByLabelText("Product ID")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Product" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Reason"), "lost");
    await userEvent.click(
      screen.getByRole("button", { name: "Apply filters" }),
    );
    expect(router.push).toHaveBeenCalledWith("/admin/inventory/7?reason=lost");
  });

  it("shows empty and error states", () => {
    const { rerender } = render(
      <MovementsView
        query={{ page: 1 }}
        result={{ ok: true, data: { items: [], pagination } }}
        basePath="/x"
        perProduct={false}
      />,
    );
    expect(screen.getByText("No movements found")).toBeInTheDocument();
    rerender(
      <MovementsView
        query={{ page: 1 }}
        result={{ ok: false, message: "Nope", correlationId: null }}
        basePath="/x"
        perProduct={false}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Nope");
  });
});
