import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CartCount } from "@/components/cart/cart-link";

import { AccountAreaView } from "./account-area";

const mocks = vi.hoisted(() => ({ getSession: vi.fn(), fetchCart: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: { signOut: vi.fn() } }));
vi.mock("@/lib/auth/session", () => ({ getSession: mocks.getSession }));
vi.mock("@/lib/commerce/server", () => ({ fetchCart: mocks.fetchCart }));

beforeEach(() => vi.clearAllMocks());

const user = { email: "root@example.test", display_name: "Root" };
const staff = {
  authenticated: true,
  user,
  roles: ["administrator"],
  permissions: ["dashboard.read"],
};

describe("storefront header for staff", () => {
  it("shows an Admin link and no customer menu entries", async () => {
    render(<AccountAreaView session={staff} />);
    expect(screen.getByRole("link", { name: "Admin" })).toHaveAttribute(
      "href",
      "/admin",
    );
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /Account menu/ }));
    expect(
      screen.queryByRole("menuitem", { name: "Orders" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeVisible();
  });

  it("shows no Admin link to a customer", () => {
    render(<AccountAreaView session={{ authenticated: true, user }} />);
    expect(
      screen.queryByRole("link", { name: "Admin" }),
    ).not.toBeInTheDocument();
  });

  it("does not fetch the cart for staff (it would answer 403)", async () => {
    mocks.getSession.mockResolvedValue(staff);
    expect(await CartCount()).toBeNull();
    expect(mocks.fetchCart).not.toHaveBeenCalled();
  });

  it("still loads the cart count for a customer", async () => {
    mocks.getSession.mockResolvedValue({ authenticated: true, user });
    mocks.fetchCart.mockResolvedValue({ item_count: 3 });
    render(await CartCount());
    expect(screen.getByRole("link", { name: "Cart, 3 items" })).toBeVisible();
  });
});
