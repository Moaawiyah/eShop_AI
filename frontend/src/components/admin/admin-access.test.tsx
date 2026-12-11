import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AdminPage } from "./admin-page";
import { NotAuthorized } from "./not-authorized";

const access = vi.hoisted(() => ({ loadAdminAccess: vi.fn() }));
vi.mock("@/lib/admin/access", () => access);

beforeEach(() => vi.clearAllMocks());

describe("NotAuthorized", () => {
  it("explains the 403 without admin chrome", () => {
    render(<NotAuthorized />);
    expect(
      screen.getByRole("heading", { level: 1, name: "Not authorized" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Back to the store" }),
    ).toHaveAttribute("href", "/");
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });
});

describe("AdminPage", () => {
  it("renders its content when the permission is held", async () => {
    access.loadAdminAccess.mockResolvedValue({
      displayName: "Ada",
      permissions: ["audit.read"],
    });
    render(await AdminPage({ permission: "audit.read", children: "Secret" }));
    expect(screen.getByText("Secret")).toBeInTheDocument();
  });

  it("accepts any one of several permissions", async () => {
    access.loadAdminAccess.mockResolvedValue({
      displayName: "Ada",
      permissions: ["audit.read_own"],
    });
    render(
      await AdminPage({
        permission: ["audit.read", "audit.read_own"],
        children: "Own audit",
      }),
    );
    expect(screen.getByText("Own audit")).toBeInTheDocument();
  });

  it("shows the 403 view when it is not", async () => {
    access.loadAdminAccess.mockResolvedValue({
      displayName: "Ada",
      permissions: ["dashboard.read"],
    });
    render(await AdminPage({ permission: "roles.manage", children: "Secret" }));
    expect(screen.queryByText("Secret")).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Not authorized" }),
    ).toBeInTheDocument();
  });
});
