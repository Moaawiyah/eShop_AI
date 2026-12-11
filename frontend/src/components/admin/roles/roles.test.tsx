import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { AdminUser, AdminUserList } from "@/lib/api/models";

import { RolesView } from "./roles-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  findByEmail: vi.fn(),
  grantRole: vi.fn(),
  revokeRole: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ rolesApi: api }));

beforeEach(() => vi.clearAllMocks());

const admin: AdminUser = {
  id: 1,
  email: "root@example.test",
  display_name: "Root <b>Admin</b>",
  is_active: true,
  roles: ["administrator"],
};
const customer: AdminUser = {
  id: 2,
  email: "ada@example.test",
  display_name: "Ada",
  is_active: true,
  roles: [],
};

function list(items: AdminUser[], pages = 1): AdminUserList {
  return {
    items,
    pagination: {
      page: 1,
      page_size: 20,
      total_items: items.length,
      total_pages: pages,
    },
  };
}

function view(items: AdminUser[] = [admin], pages = 1) {
  return render(<RolesView staff={{ ok: true, data: list(items, pages) }} />);
}

function problem(status: number, code: string) {
  return new ApiError({ status, code, title: "t", detail: "d" });
}

describe("RolesView staff list", () => {
  it("lists staff with their roles and renders names as text", () => {
    view();
    const row = screen.getByRole("row", { name: /root/i });
    expect(within(row).getByText("Administrator")).toBeInTheDocument();
    expect(screen.getByText("Root <b>Admin</b>")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
  });

  it("shows an empty state", () => {
    view([]);
    expect(screen.getByText("No staff yet")).toBeInTheDocument();
  });

  it("paginates with links", () => {
    view([admin], 3);
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute(
      "href",
      "/admin/roles?page=2",
    );
  });

  it("shows the load error with its reference", () => {
    render(
      <RolesView
        staff={{
          ok: false,
          message: "You do not have permission to do that.",
          correlationId: "req-9",
        }}
      />,
    );
    expect(
      screen.getByRole("heading", { name: "Could not load this data" })
        .parentElement,
    ).toHaveTextContent("req-9");
  });
});

describe("grant flow", () => {
  async function lookUp(
    user: ReturnType<typeof userEvent.setup>,
    email: string,
  ) {
    await user.type(screen.getByLabelText(/User email/), email);
    await user.click(screen.getByRole("button", { name: "Look up" }));
  }

  it("looks a user up by exact email, grants and refreshes", async () => {
    const user = userEvent.setup();
    api.findByEmail.mockResolvedValue(customer);
    api.grantRole.mockResolvedValue({
      ...customer,
      roles: ["administrator"],
    });
    view();

    await lookUp(user, "ada@example.test");
    expect(api.findByEmail).toHaveBeenCalledWith("ada@example.test");
    await user.click(
      await screen.findByRole("button", { name: /Grant Administrator to Ada/ }),
    );

    expect(api.grantRole).toHaveBeenCalledWith(2, "administrator");
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Ada now holds the Administrator role.",
    );
    expect(router.refresh).toHaveBeenCalled();
  });

  it("does not offer a grant to an existing administrator", async () => {
    const user = userEvent.setup();
    api.findByEmail.mockResolvedValue(admin);
    view();
    await lookUp(user, "root@example.test");
    expect(
      await screen.findByText("Already holds the Administrator role."),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: /Grant administrator to/ }),
    ).not.toBeInTheDocument();
  });

  it("maps 404 target_not_found to a clear message", async () => {
    const user = userEvent.setup();
    api.findByEmail.mockRejectedValue(problem(404, "target_not_found"));
    view();
    await lookUp(user, "nobody@example.test");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No matching user was found.",
    );
    expect(api.grantRole).not.toHaveBeenCalled();
  });
});

describe("granting each role", () => {
  it.each([
    ["Catalog Manager", "catalog_manager"],
    ["Order Manager", "order_manager"],
    ["DevOps Operator", "devops_operator"],
    ["Administrator", "administrator"],
  ])("grants %s", async (label, value) => {
    const user = userEvent.setup();
    api.findByEmail.mockResolvedValue(customer);
    api.grantRole.mockResolvedValue({ ...customer, roles: [value] });
    view();
    await user.type(screen.getByLabelText(/User email/), "ada@example.test");
    await user.click(screen.getByRole("button", { name: "Look up" }));
    await user.click(screen.getByRole("radio", { name: new RegExp(label) }));
    await user.click(
      await screen.findByRole("button", { name: new RegExp(`Grant ${label}`) }),
    );
    expect(api.grantRole).toHaveBeenCalledWith(2, value);
  });

  it("shows a description for every role", () => {
    view();
    expect(screen.getAllByRole("radio")).toHaveLength(4);
    expect(screen.getByText(/Everything: catalog/)).toBeVisible();
    expect(screen.getByText(/No customer, order, catalog/)).toBeVisible();
  });

  it("shows several roles of one user, each revocable", () => {
    view([{ ...customer, roles: ["catalog_manager", "order_manager"] }]);
    expect(
      within(screen.getByRole("row", { name: /Ada/ })).getByText(
        "Catalog Manager",
      ),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: /Revoke Order Manager from Ada/ }),
    ).toBeVisible();
  });
});

describe("revoke flow", () => {
  async function openDialog(user: ReturnType<typeof userEvent.setup>) {
    await user.click(
      screen.getByRole("button", { name: /Revoke Administrator from/ }),
    );
    return screen.findByRole("alertdialog");
  }

  it("asks for confirmation and revokes only after confirming", async () => {
    const user = userEvent.setup();
    api.revokeRole.mockResolvedValue({ ...admin, roles: [] });
    view();

    const dialog = await openDialog(user);
    expect(api.revokeRole).not.toHaveBeenCalled();
    await user.click(
      within(dialog).getByRole("button", { name: "Revoke role" }),
    );

    await waitFor(() =>
      expect(api.revokeRole).toHaveBeenCalledWith(1, "administrator"),
    );
    await waitFor(() =>
      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument(),
    );
    expect(router.refresh).toHaveBeenCalled();
  });

  it("cancelling revokes nothing", async () => {
    const user = userEvent.setup();
    view();
    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Keep role" }));
    expect(api.revokeRole).not.toHaveBeenCalled();
  });

  it("maps 409 last_administrator and keeps the dialog open", async () => {
    const user = userEvent.setup();
    api.revokeRole.mockRejectedValue(problem(409, "last_administrator"));
    view();
    const dialog = await openDialog(user);
    await user.click(
      within(dialog).getByRole("button", { name: "Revoke role" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "last active administrator",
    );
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(router.refresh).not.toHaveBeenCalled();
  });
});
