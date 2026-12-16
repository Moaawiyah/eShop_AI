import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AdminShell } from "./admin-shell";

const path = "/admin/audit";
vi.mock("next/navigation", () => ({
  usePathname: () => path,
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("next-themes", () => ({
  useTheme: () => ({ theme: "system", setTheme: vi.fn() }),
}));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: { signOut: vi.fn() } }));

const ALL = [
  "dashboard.read",
  "catalog.read",
  "inventory.read",
  "imports.read",
  "jobs.read",
  "orders.read",
  "customers.read",
  "audit.read",
  "roles.manage",
];

function shell(permissions: string[] = ALL) {
  return render(
    <AdminShell permissions={permissions} displayName="Ada">
      <h1>Page</h1>
    </AdminShell>,
  );
}

const sidebar = () => screen.getByRole("navigation", { name: "Admin" });

describe("AdminShell navigation", () => {
  it("renders only the items the permissions allow", () => {
    shell(["audit.read", "dashboard.read"]);
    const links = within(sidebar()).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "Dashboard",
      "Analytics",
      "Audit",
    ]);
  });

  it("renders all thirteen items for a full administrator", () => {
    shell();
    expect(within(sidebar()).getAllByRole("link")).toHaveLength(13);
  });

  it("marks only the active item with aria-current", () => {
    shell();
    const current = within(sidebar())
      .getAllByRole("link")
      .filter((link) => link.getAttribute("aria-current") === "page");
    expect(current.map((link) => link.textContent)).toEqual(["Audit"]);
  });

  it("has a skip link as the first tab stop and a main landmark", async () => {
    const user = userEvent.setup();
    shell();
    await user.tab();
    expect(
      screen.getByRole("link", { name: "Skip to main content" }),
    ).toHaveFocus();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
  });
});

describe("AdminShell sidebar", () => {
  it("collapses and expands with the keyboard and reports its state", async () => {
    const user = userEvent.setup();
    shell();
    const toggle = screen.getByRole("button", { name: "Collapse sidebar" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    toggle.focus();
    await user.keyboard("{Enter}");
    const expand = screen.getByRole("button", { name: "Expand sidebar" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(expand).toHaveFocus();
    // Labels stay available to assistive technology while collapsed.
    expect(
      within(sidebar()).getByRole("link", { name: "Audit" }),
    ).toBeInTheDocument();

    await user.keyboard(" ");
    expect(
      screen.getByRole("button", { name: "Collapse sidebar" }),
    ).toBeInTheDocument();
  });

  it("opens the drawer, navigates and closes on Escape", async () => {
    const user = userEvent.setup();
    shell();
    await user.click(screen.getByRole("button", { name: "Open admin menu" }));
    const drawer = screen.getByRole("navigation", { name: "Admin mobile" });
    expect(within(drawer).getAllByRole("link")).toHaveLength(13);

    await user.keyboard("{Escape}");
    expect(
      screen.queryByRole("navigation", { name: "Admin mobile" }),
    ).not.toBeInTheDocument();
  });
});
