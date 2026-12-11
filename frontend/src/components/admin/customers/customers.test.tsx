import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type {
  CustomerDetail,
  CustomerList,
  CustomerSummary,
} from "@/lib/api/models";

import { CustomerDetailView } from "./customer-detail";
import { CustomersView } from "./customers-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({ setActive: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ customersApi: api }));

beforeEach(() => vi.clearAllMocks());

const active: CustomerSummary = {
  id: 5,
  masked_email: "a***@example.test",
  masked_name: "A*** L***",
  is_active: true,
  created_at: "2026-11-01T10:00:00Z",
};
const disabled: CustomerSummary = { ...active, id: 6, is_active: false };
const pagination = { page: 1, page_size: 20, total_items: 2, total_pages: 1 };

function list(items: CustomerSummary[]): CustomerList {
  return { items, pagination };
}

const detail: CustomerDetail = {
  id: 5,
  email: "ada@example.test",
  display_name: "Ada <i>L</i>",
  is_active: true,
  is_staff: false,
  created_at: "2026-11-01T10:00:00Z",
  order_count: 3,
  total_spent_cents: 45000,
  addresses: [
    {
      id: 1,
      city: "Austin",
      region: "TX",
      postal_code: "73301",
      country_code: "US",
      is_default: true,
    },
  ],
};

function problem(status: number, code: string) {
  return new ApiError({ status, code, title: "t", detail: "d" });
}

describe("CustomersView", () => {
  it("renders masked values only, with active and disabled badges", () => {
    render(
      <CustomersView
        query={{ page: 1 }}
        result={{ ok: true, data: list([active, disabled]) }}
      />,
    );
    expect(screen.getAllByText("A*** L***")).toHaveLength(2);
    expect(screen.getAllByText("a***@example.test")).toHaveLength(2);
    expect(screen.getByText("Active")).toBeInTheDocument();
    expect(screen.getByText("Disabled")).toBeInTheDocument();
    expect(screen.queryByText(/ada@/)).toBeNull();
    expect(
      screen.getAllByRole("link", { name: "A*** L***" })[0],
    ).toHaveAttribute("href", "/admin/customers/5");
  });

  it("searches by exact email through the URL", async () => {
    render(
      <CustomersView
        query={{ email: "old@example.test", page: 1 }}
        result={{ ok: true, data: list([active]) }}
      />,
    );
    const input = screen.getByLabelText("Exact email address");
    expect(input).toHaveValue("old@example.test");
    await userEvent.clear(input);
    await userEvent.type(input, "ada@example.test");
    await userEvent.click(
      screen.getByRole("button", { name: "Apply filters" }),
    );
    expect(router.push).toHaveBeenCalledWith(
      "/admin/customers?email=ada%40example.test",
    );
  });

  it("shows empty and error states", () => {
    const { rerender } = render(
      <CustomersView
        query={{ page: 1 }}
        result={{ ok: true, data: list([]) }}
      />,
    );
    expect(screen.getByText("No customers found")).toBeInTheDocument();
    rerender(
      <CustomersView
        query={{ page: 1 }}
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

describe("CustomerDetailView", () => {
  it("shows the API values as text and limited addresses", () => {
    render(<CustomerDetailView customer={detail} canWrite />);
    expect(screen.getByText("Ada <i>L</i>")).toBeInTheDocument();
    expect(document.querySelector("i")).toBeNull();
    expect(screen.getByText("ada@example.test")).toBeInTheDocument();
    expect(screen.getByText("$450.00")).toBeInTheDocument();
    expect(screen.getByText(/Austin, TX 73301/)).toBeInTheDocument();
  });

  it("hides the action without customers.write", () => {
    render(<CustomerDetailView customer={detail} canWrite={false} />);
    expect(screen.queryByRole("button", { name: /Disable|Enable/ })).toBeNull();
  });

  it("disables after a confirmation that explains session revocation", async () => {
    api.setActive.mockResolvedValue({});
    render(<CustomerDetailView customer={detail} canWrite />);
    await userEvent.click(
      screen.getByRole("button", { name: "Disable account" }),
    );
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveTextContent(/sessions are revoked/);
    expect(api.setActive).not.toHaveBeenCalled();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Disable account" }),
    );
    await waitFor(() => expect(api.setActive).toHaveBeenCalledWith(5, false));
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
  });

  it("enables a disabled customer", async () => {
    api.setActive.mockResolvedValue({});
    render(
      <CustomerDetailView
        customer={{ ...detail, is_active: false }}
        canWrite
      />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Enable account" }),
    );
    await userEvent.click(
      within(screen.getByRole("alertdialog")).getByRole("button", {
        name: "Enable account",
      }),
    );
    await waitFor(() => expect(api.setActive).toHaveBeenCalledWith(5, true));
  });

  it.each([
    [409, "cannot_disable_self", /your own account/],
    [409, "last_administrator", /last active administrator/],
    [403, "permission_denied", /permission/],
    [404, "customer_not_found", /customer was not found/],
  ])("maps %i %s", async (status, code, pattern) => {
    api.setActive.mockRejectedValue(problem(status, code));
    render(<CustomerDetailView customer={detail} canWrite />);
    await userEvent.click(
      screen.getByRole("button", { name: "Disable account" }),
    );
    const dialog = screen.getByRole("alertdialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Disable account" }),
    );
    expect(await within(dialog).findByText(pattern)).toBeInTheDocument();
    expect(router.refresh).not.toHaveBeenCalled();
  });
});
